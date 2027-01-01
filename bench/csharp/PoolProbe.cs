using System.Reflection;
using System.Runtime.InteropServices;
using Http11;

// Diagnostic companion to bench.uploads. It reads the server's own count of
// the upload blocks it lent and got back (src/csharp/BodyBlocks.cs).
sealed class PoolProbe
{
    const BindingFlags Hidden = BindingFlags.Instance | BindingFlags.NonPublic;
    static readonly Type Blocks = typeof(HttpServer).Assembly.GetType("BodyBlocks", true)!;
    static readonly object Stock = Blocks.GetProperty("Shared", BindingFlags.Static | BindingFlags.NonPublic)!.GetValue(null)!;
    readonly List<WeakReference<byte[]>> delivered = [];

    static readonly object[] Shelves = (object[])Blocks.GetField("shelves", Hidden)!.GetValue(Stock)!;

    static long Read(string name) => Shelves.Sum(shelf => (long)shelf.GetType().GetField(name)!.GetValue(shelf)!);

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
        long[] snapshot = [heap, count, live, Read("Rented"), Read("Returned")];
        Console.WriteLine(string.Join(",", snapshot));
    }

    public static async Task Run(int port)
    {
        var probe = new PoolProbe();
        using var stop = new CancellationTokenSource();
        var listener = HttpServer.ListenAsync(new ServerOptions { Port = port }, probe.Echo, stop.Token);
        Console.WriteLine("heap_bytes,delivered,alive,rented_bytes,returned_bytes");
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
