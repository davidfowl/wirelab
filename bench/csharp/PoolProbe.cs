using System.Buffers;
using System.Diagnostics.Tracing;
using System.Runtime.InteropServices;
using Http11;

// Diagnostic companion to bench.uploads. The observer itself allocates,
// so use separate, uninstrumented example processes for CPU comparisons.
sealed class PoolProbe : EventListener
{
    const int Threshold = 64 * 1024;
    readonly List<WeakReference<byte[]>> delivered = [];
    static readonly int BytePool = ArrayPool<byte>.Shared.GetHashCode();
    long rented, returned, allocated, discarded;
    int largest;

    protected override void OnEventSourceCreated(EventSource source)
    {
        if (source.Name == "System.Buffers.ArrayPoolEventSource")
            EnableEvents(source, EventLevel.Verbose);
    }

    protected override void OnEventWritten(EventWrittenEventArgs e)
    {
        if (e.Payload is not { Count: >= 3 } fields || fields[2] is not int pool || pool != BytePool ||
            fields[1] is not int size || size < Threshold) return;

        lock (this)
        {
            switch (e.EventName)
            {
                case "BufferRented": rented += size; largest = Math.Max(largest, size); break;
                case "BufferReturned": returned += size; break;
                case "BufferAllocated": allocated += size; break;
                case "BufferTrimmed":
                case "BufferDropped": discarded += size; break;
            }
        }
    }

    ValueTask<HttpResponse> Echo(HttpRequest request, CancellationToken token)
    {
        if (request.Method == "GET" && request.Path == "/")
            return new(HttpResponse.Text("Hello World!"));
        if (request.Method != "POST" || request.Path != "/echo" ||
            !MemoryMarshal.TryGetArray(request.Body, out var segment) || segment.Array == null)
            throw new InvalidDataException("Expected an array-backed upload");
        lock (delivered) delivered.Add(new(segment.Array));
        return new(new HttpResponse(200, request.Body));
    }

    void Report(bool collect)
    {
        long heap = GC.GetTotalMemory(collect);
        int live, count;
        lock (delivered)
        {
            count = delivered.Count;
            live = delivered.Count(reference => reference.TryGetTarget(out _));
        }
        long[] snapshot;
        lock (this) snapshot = [heap, count, live, rented, returned, allocated, discarded, largest];
        Console.WriteLine(string.Join(",", snapshot));
    }

    public static async Task Run(int port)
    {
        using var probe = new PoolProbe();
        using var stop = new CancellationTokenSource();
        var listener = HttpServer.ListenAsync(new ServerOptions { Port = port }, probe.Echo, stop.Token);
        Console.WriteLine("heap_bytes,delivered,alive,rented_bytes,returned_bytes,allocated_bytes,discarded_bytes,largest_rental");
        string? line;
        while ((line = Console.ReadLine()) is not (null or "stop"))
        {
            if (line is not ("sample" or "collect")) throw new InvalidDataException();
            probe.Report(line == "collect");
        }
        stop.Cancel();
        try { await listener; }
        catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
        if (line == "stop") probe.Report(false);
    }
}
