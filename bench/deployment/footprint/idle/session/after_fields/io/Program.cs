using System.Diagnostics;
using System.Threading.Tasks.Sources;
using Http11;

bool checkOnly = args is ["check"];
if (!checkOnly) Console.WriteLine("mode,connections,requests,reads,registrations,suspensions,replies,allocated_bytes,cpu_ticks");
foreach (var (mode, read, write) in new[] {
    ("inline", false, false), ("body", true, false), ("write", false, true), ("both", true, true) })
{
    using var peer = new Peer(read, write);
    peer.Measure(mode, checkOnly);
}

// Like SuspendedReadProbe, drive one pending operation at a time. Complete
// it on this thread only after the continuation has been registered.
sealed class Peer(bool delayBody, bool delayWrite) : ProbeStream, IValueTaskSource<int>, IValueTaskSource
{
    const int Batch = 64, Warm = 128, Rounds = 1024;
    readonly int owner = Environment.CurrentManagedThreadId;
    readonly ServerMetrics metrics = new();
    ManualResetValueTaskSourceCore<int> source;
    Memory<byte> input;
    ReadOnlyMemory<byte> output;
    int reads, handled, replies, registrations, suspensions, resumed;

    void CheckThread()
    {
        if (owner != Environment.CurrentManagedThreadId)
            throw new InvalidOperationException("Changed driver thread");
    }

    public ValueTaskSourceStatus GetStatus(short token) => source.GetStatus(token);
    public void OnCompleted(Action<object?> action, object? state, short token, ValueTaskSourceOnCompletedFlags flags)
    {
        CheckThread();
        source.OnCompleted(action, state, token, flags);
        registrations++;
    }

    public int GetResult(short token)
    {
        CheckThread();
        resumed++;
        return source.GetResult(token);
    }

    void IValueTaskSource.GetResult(short token) => GetResult(token);

    ReadOnlySpan<byte> Body => (replies & 1) == 0 ? "abc"u8 : "xyz"u8;

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        if (resumed != registrations || reads / 2 != replies || handled != replies)
            throw new InvalidDataException("Read out of order");
        if ((reads++ & 1) == 0)
        {
            var head = "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\n\r\n"u8;
            head.CopyTo(buffer.Span);
            return new(head.Length);
        }
        if (!delayBody)
        {
            Body.CopyTo(buffer.Span);
            return new(Body.Length);
        }
        source.Reset();
        input = buffer;
        return new(this, source.Version);
    }

    ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
    {
        CheckThread();
        if (handled != replies || reads != 2 * (replies + 1) || request.Method != "POST" ||
            request.Target != "/" || request.Authority != "a" || !request.Body.Span.SequenceEqual(Body) ||
            request.Headers.Count != 2 || request.Headers[0] != new HttpField("host", "a") ||
            request.Headers[1] != new HttpField("content-length", "3") || request.Trailers.Count != 0)
            throw new InvalidDataException("Request");
        handled++;
        return new(new HttpResponse(200, request.Body));
    }

    void Reply(ReadOnlyMemory<byte> data)
    {
        var bytes = ResponseFields(data.Span, (replies + 1) % Batch == 0);
        var field = "\r\nContent-Length: 3\r\n\r\n"u8;
        if (!bytes.StartsWith(field) || !bytes[field.Length..].SequenceEqual(Body))
            throw new InvalidDataException("Echo");
        replies++;
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        if (resumed != registrations || handled != replies + 1) throw new InvalidDataException("Write out of order");
        if (!delayWrite)
        {
            Reply(data);
            return default;
        }
        source.Reset();
        output = data;
        return new(this, source.Version);
    }

    void Resume()
    {
        if (input.IsEmpty == output.IsEmpty || registrations != suspensions + 1 || resumed != suspensions)
            throw new InvalidDataException("Expected one registered operation");
        int count = input.IsEmpty ? 0 : Body.Length;
        if (count == 0) Reply(output);
        else Body.CopyTo(input.Span);
        input = default;
        output = default;
        suspensions++;
        source.SetResult(count);
    }

    public void Measure(string mode, bool checkOnly)
    {
        var options = new ServerOptions { MaxRequests = Batch, Metrics = metrics };
        RequestHandler handler = Handle;
        void Repeat(int connections)
        {
            reads = handled = replies = registrations = suspensions = resumed = 0;
            for (int i = 1; i <= connections; i++)
            {
                var task = HttpServer.ServeConnectionAsync(this, options, handler);
                while (!task.IsCompleted) Resume();
                task.GetAwaiter().GetResult();
                int expected = replies * ((delayBody ? 1 : 0) + (delayWrite ? 1 : 0));
                if (!input.IsEmpty || !output.IsEmpty || replies != i * Batch || reads != 2 * replies ||
                    handled != replies || registrations != expected || suspensions != expected || resumed != expected)
                    throw new InvalidDataException("Incomplete connection");
            }
        }

        if (checkOnly)
        {
            Repeat(1);
            return;
        }
        Repeat(Warm);
        using var process = Process.GetCurrentProcess();
        var cpu = process.TotalProcessorTime;
        long before = GC.GetAllocatedBytesForCurrentThread();
        Repeat(Rounds);
        long allocated = GC.GetAllocatedBytesForCurrentThread() - before;
        long ticks = (process.TotalProcessorTime - cpu).Ticks;
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            if (metrics[outcome] != (outcome == ExchangeOutcome.Completed ? (Warm + Rounds) * Batch : 0))
                throw new InvalidDataException(outcome.ToString());
        Console.WriteLine($"{mode},{Rounds},{handled},{reads},{registrations},{suspensions},{replies},{allocated},{ticks}");
    }
}
