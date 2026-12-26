using System.Diagnostics;
using System.Text;
using Http11;

// Same echo, with or without access to the length spelling. Exercise
// endpoint registration once and the public connection API in each batch.
sealed class EndpointProbe : ProbeStream
{
    const int Batch = 64;
    readonly byte[] input;
    readonly EndpointPlan plan;
    int completed;
    bool pending;

    EndpointProbe(string digits, bool selected)
    {
        input = Encoding.ASCII.GetBytes("POST / HTTP/1.1\r\nHost: example.org\r\nContent-Length: " + digits + "\r\n\r\nabc");
        var field = selected ? EndpointField.Required("Content-Length") : EndpointField.None;
        plan = new EndpointPlan(new() { MaxRequests = Batch }, [
            Endpoint.Borrowed("POST", "/", field, request =>
            {
                if (request.SingleValue != (selected ? digits : null) || !request.Body.SequenceEqual("abc"u8))
                    throw new InvalidDataException("Request");
                return request.Echo();
            })
        ]);
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        if (completed >= Batch || pending) throw new InvalidDataException("Read order");
        input.CopyTo(buffer);
        return new(input.Length);
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        var bytes = buffer.Span;
        if (!pending)
        {
            bytes = ResponseFields(bytes, completed + 1 == Batch);
            var length = "\r\nContent-Length: 3\r\n\r\n"u8;
            if (!bytes.StartsWith(length)) throw new InvalidDataException("Length");
            bytes = bytes[length.Length..];
            if (bytes.IsEmpty)
            {
                pending = true;
                return ValueTask.CompletedTask;
            }
        }
        if (!bytes.SequenceEqual("abc"u8)) throw new InvalidDataException("Echo");
        pending = false;
        completed++;
        return ValueTask.CompletedTask;
    }

    void Run(int batches)
    {
        for (int i = 0; i < batches; i++)
        {
            completed = 0;
            Task task = plan.ServeConnectionAsync(this);
            if (!task.IsCompleted) throw new InvalidOperationException("Asynchronous completion");
            task.GetAwaiter().GetResult();
            if (pending || completed != Batch) throw new InvalidDataException("Incomplete batch");
        }
    }

    static void Main(string[] args)
    {
        if (args is ["control"])
        {
            // Let the driver alternate already-warm processes within one
            // workload. The timer never spans a console read or write.
            foreach (int padding in new[] { 0, 7, 1024 })
            foreach (bool keep in new[] { false, true })
            {
                using var peer = new EndpointProbe(new string('0', padding) + "3", keep);
                peer.Run(64);
                Console.WriteLine("ready");
                for (int i = 0; i < 24; i++)
                {
                    if (Console.ReadLine() != "go") throw new InvalidDataException("Start");
                    long startNs = ThreadClock.Now();
                    peer.Run(128);
                    Console.WriteLine($"{padding},{keep},{128 * Batch},{ThreadClock.Now() - startNs}");
                }
            }
            return;
        }
        const int batches = 512;
        using var process = Process.GetCurrentProcess();
        foreach (int zeros in new[] { 0, 7, 1024 })
        foreach (bool selected in new[] { false, true })
        {
            using var stream = new EndpointProbe(new string('0', zeros) + "3", selected);
            stream.Run(64);
            var start = process.TotalProcessorTime;
            long before = GC.GetAllocatedBytesForCurrentThread();
            stream.Run(batches);
            long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
            long ticks = (process.TotalProcessorTime - start).Ticks;
            Console.WriteLine($"{zeros},{selected},{batches * Batch},{ticks},{bytes}");
        }
    }
}

static class ThreadClock
{
    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
    struct Timespec { public long seconds, nanoseconds; }

    [System.Runtime.InteropServices.DllImport("libc")]
    static extern int clock_gettime(int clock, out Timespec time);

    public static long Now()
    {
        if (clock_gettime(3, out var time) != 0) throw new Exception("Linux thread clock unavailable");
        return time.seconds * 1_000_000_000 + time.nanoseconds;
    }
}
