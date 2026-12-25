using System.Diagnostics;
using System.Threading.Tasks.Sources;
using Http11;

// One 8 KiB request, always eight identical 1 KiB refills. Only the number
// of refills held until the reader registers a continuation varies.
sealed class UploadReadProbe : ProbeStream, IValueTaskSource<int>
{
    const int Block = 1024, Blocks = 8;
    readonly int thread = Environment.CurrentManagedThreadId;
    readonly byte[] destination = new byte[Block];
    readonly ServerOptions options = new() { MaxRequests = 1 };
    ManualResetValueTaskSourceCore<int> source;
    Memory<byte> pending;
    int waits, reads, registrations, resumes, replies;

    void CheckThread()
    {
        if (Environment.CurrentManagedThreadId != thread)
            throw new InvalidOperationException("Thread changed during allocation measurement");
    }

    int Deliver(Memory<byte> memory)
    {
        memory.Span[..Block].Fill((byte)reads);
        return Block;
    }

    public override ValueTask<int> ReadAsync(Memory<byte> memory, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        if (!pending.IsEmpty || ++reads > Blocks + 1) throw new InvalidDataException("Unexpected refill");
        if (reads == 1)
        {
            var head = "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 8192\r\n\r\n"u8;
            head.CopyTo(memory.Span);
            return new(head.Length);
        }
        if (reads - 1 > waits) return new(Deliver(memory));
        source.Reset();
        pending = memory;
        return new(this, source.Version);
    }

    ValueTaskSourceStatus IValueTaskSource<int>.GetStatus(short token) => source.GetStatus(token);
    int IValueTaskSource<int>.GetResult(short token) => source.GetResult(token);
    void IValueTaskSource<int>.OnCompleted(Action<object?> continuation, object? state, short token,
        ValueTaskSourceOnCompletedFlags flags)
    {
        CheckThread();
        source.OnCompleted(continuation, state, token, flags);
        registrations++;
    }

    async ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken token)
    {
        if (request.Method != "POST" || body.ContentLength != Block * Blocks)
            throw new InvalidDataException("Wrong request");
        for (int n = 0; n < Blocks; n++)
        {
            if (await body.ReadAsync(destination) != Block ||
                destination.AsSpan().ContainsAnyExcept((byte)(n + 2)))
                throw new InvalidDataException("Bad upload block");
            CheckThread();
        }
        if (!body.IsComplete || await body.ReadAsync(destination) != 0)
            throw new InvalidDataException("Wrong boundary");
        return new HttpResponse(200);
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        if (++replies != 1 || !ResponseFields(bytes.Span, true).SequenceEqual("\r\nContent-Length: 0\r\n\r\n"u8))
            throw new InvalidDataException("Unexpected response");
        return ValueTask.CompletedTask;
    }

    void Repeat(StreamingRequestHandler handler, int requests)
    {
        for (int i = 0; i < requests; i++)
        {
            reads = registrations = resumes = replies = 0;
            var connection = HttpServer.ServeConnectionAsync(this, options, handler);
            while (!connection.IsCompleted)
            {
                if (pending.IsEmpty || registrations != resumes + 1)
                    throw new InvalidDataException("Expected a suspended refill");
                int count = Deliver(pending);
                pending = default;
                resumes++;
                source.SetResult(count);
            }
            connection.GetAwaiter().GetResult();
            if (reads != Blocks + 1 || registrations != waits || resumes != waits || replies != 1)
                throw new InvalidDataException("Unexpected suspension count or missing reply");
        }
    }

    internal static void Run()
    {
        using var process = Process.GetCurrentProcess();
        using var probe = new UploadReadProbe();
        StreamingRequestHandler handler = probe.Handle;
        const int requests = 4096;
        Console.WriteLine("trial,waits,requests,allocated_bytes,cpu_ticks,wall_ticks");
        foreach (int count in new[] { 0, 1, Blocks })
        {
            probe.waits = count;
            probe.Repeat(handler, 1024);
            for (int trial = 1; trial <= 5; trial++)
            {
                var cpu = process.TotalProcessorTime;
                long start = Stopwatch.GetTimestamp();
                long before = GC.GetAllocatedBytesForCurrentThread();
                probe.Repeat(handler, requests);
                long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
                var elapsed = Stopwatch.GetElapsedTime(start);
                var used = process.TotalProcessorTime - cpu;
                Console.WriteLine($"{trial},{count},{requests},{bytes},{used.Ticks},{elapsed.Ticks}");
            }
        }
    }
}
