using System.Threading.Tasks.Sources;
using Http11;

// Every mode splits Host at the same byte. The driver withholds selected
// fragments until the server has returned and registered its continuation.
sealed class SuspendedReadProbe(bool delayFirst, bool delayField) : ProbeStream, IValueTaskSource<int>
{
    const int Batch = 64, Rounds = 128;
    readonly int owner = Environment.CurrentManagedThreadId;
    ManualResetValueTaskSourceCore<int> source;
    Memory<byte> pending;
    int reads, registrations, suspensions, handled, replies;

    void CheckThread()
    {
        if (Environment.CurrentManagedThreadId != owner)
            throw new InvalidOperationException("Allocation measurement changed threads");
    }

    int Deliver(Memory<byte> destination)
    {
        var bytes = (reads & 1) == 0 ? "st: example.org\r\n\r\n"u8 :
            (replies & 1) == 0 ? "GET /a HTTP/1.1\r\nHo"u8 : "GET /b HTTP/1.1\r\nHo"u8;
        bytes.CopyTo(destination.Span);
        return bytes.Length;
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        if (!pending.IsEmpty || handled != replies || reads / 2 != replies)
            throw new InvalidDataException("Unexpected read");
        bool first = (reads++ & 1) == 0;
        if (!(first ? delayFirst : delayField)) return new(Deliver(buffer));
        source.Reset();
        pending = buffer;
        return new(this, source.Version);
    }

    ValueTaskSourceStatus IValueTaskSource<int>.GetStatus(short token) => source.GetStatus(token);
    int IValueTaskSource<int>.GetResult(short token)
    {
        CheckThread();
        return source.GetResult(token);
    }

    void IValueTaskSource<int>.OnCompleted(Action<object?> continuation, object? state, short token,
        ValueTaskSourceOnCompletedFlags flags)
    {
        CheckThread();
        source.OnCompleted(continuation, state, token, flags);
        registrations++;
    }

    ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
    {
        CheckThread();
        if (handled != replies || reads != 2 * (replies + 1) || request.Method != "GET" ||
            request.Target != ((replies & 1) == 0 ? "/a" : "/b") || request.Authority != "example.org" ||
            request.Headers.Count != 1 || request.Headers[0] != new HttpField("host", "example.org"))
            throw new InvalidDataException("Unexpected request or successor");
        handled++;
        return new(new HttpResponse(200));
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        bool last = (replies + 1) % Batch == 0;
        if (handled != replies + 1 ||
            !ResponseFields(buffer.Span, last).SequenceEqual("\r\nContent-Length: 0\r\n\r\n"u8))
            throw new InvalidDataException("Unexpected response");
        replies++;
        return ValueTask.CompletedTask;
    }

    void Measure(string mode)
    {
        var options = new ServerOptions { MaxRequests = Batch };
        RequestHandler handler = Handle;
        void Repeat(int connections)
        {
            reads = registrations = suspensions = handled = replies = 0;
            for (int i = 1; i <= connections; i++)
            {
                var task = HttpServer.ServeConnectionAsync(this, options, handler);
                while (!task.IsCompleted)
                {
                    if (pending.IsEmpty || registrations != suspensions + 1)
                        throw new InvalidOperationException("Expected one registered read");
                    int length = Deliver(pending);
                    pending = default;
                    suspensions++;
                    // May resume the reader and register the next read inline.
                    source.SetResult(length);
                }
                task.GetAwaiter().GetResult();
                if (!pending.IsEmpty || replies != i * Batch || reads != 2 * replies || handled != replies)
                    throw new InvalidDataException("Incomplete connection");
            }
            int expected = replies * ((delayFirst ? 1 : 0) + (delayField ? 1 : 0));
            if (registrations != expected || suspensions != expected)
                throw new InvalidDataException("Unexpected suspension count");
        }

        Repeat(32);
        long before = GC.GetAllocatedBytesForCurrentThread();
        Repeat(Rounds);
        long allocated = GC.GetAllocatedBytesForCurrentThread() - before;
        Console.WriteLine($"{mode},{Rounds},{handled},{reads},{registrations},{suspensions},{replies},{allocated}");
    }

    public static void Run()
    {
        Console.WriteLine("mode,connections,requests,reads,registrations,suspensions,replies,allocated_bytes");
        foreach (var (mode, first, field) in new[] {
            ("inline", false, false), ("first", true, false), ("field", false, true), ("both", true, true) })
        {
            using var peer = new SuspendedReadProbe(first, field);
            peer.Measure(mode);
        }
    }
}
