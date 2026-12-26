#nullable enable
using System.Buffers.Text;
using System.Text;
using System.Threading.Tasks.Sources;
using Http11;

// Withhold one combined response write per request until ServeConnectionAsync
// has actually suspended. Resume inline so one thread owns the allocation count.
sealed class Suspended(byte[] input, int readSize, bool split, byte[][] bodies, byte[] length)
    : TestConnection(input), IValueTaskSource
{
    const int Batch = 64;
    readonly int owner = Environment.CurrentManagedThreadId;
    ManualResetValueTaskSourceCore<bool> source;
    ReadOnlyMemory<byte> pending;
    ReadOnlyMemory<byte> Kept { get; set; }
    int reads, calls, replies, registrations, resumes;
    bool delay;

    void CheckThread()
    {
        if (Environment.CurrentManagedThreadId != owner) throw new InvalidOperationException("Thread changed");
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        CheckThread();
        if (!pending.IsEmpty) throw new InvalidDataException("Read during write");
        // The split case delivers the head and one byte, then the remaining two.
        int width = split && (reads & 1) != 0 ? 2 : readSize;
        reads++;
        return base.ReadAsync(buffer[..Math.Min(width, buffer.Length)], token);
    }

    void CheckBody(ReadOnlySpan<byte> body)
    {
        CheckThread();
        if (calls != replies || !body.SequenceEqual(bodies[calls & 1])) throw new InvalidDataException("Request");
        calls++;
    }

    void CheckReply(ReadOnlySpan<byte> bytes)
    {
        var prefix = "HTTP/1.1 200 OK\r\nDate: "u8;
        if (calls != replies + 1 || !bytes.StartsWith(prefix) ||
            !Utf8Parser.TryParse(bytes[prefix.Length..], out DateTimeOffset _, out int n, 'R') || n != 29)
            throw new InvalidDataException("Status or date");
        bytes = bytes[(prefix.Length + n)..];
        var close = replies + 1 == Batch ? "\r\nConnection: close\r\n"u8 : "\r\n"u8;
        if (!bytes.StartsWith(close) || !bytes[close.Length..].StartsWith(length) ||
            !bytes[(close.Length + length.Length)..].SequenceEqual(bodies[replies & 1]))
            throw new InvalidDataException("Framing or echo");
        replies++;
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        if (!pending.IsEmpty) throw new InvalidDataException("Overlapping writes");
        if (!delay)
        {
            CheckReply(buffer.Span);
            return ValueTask.CompletedTask;
        }
        source.Reset();
        pending = buffer;
        return new(this, source.Version);
    }

    ValueTaskSourceStatus IValueTaskSource.GetStatus(short token) => source.GetStatus(token);
    void IValueTaskSource.GetResult(short token)
    {
        CheckThread();
        source.GetResult(token);
    }

    void IValueTaskSource.OnCompleted(Action<object?> continuation, object? state, short token,
        ValueTaskSourceOnCompletedFlags flags)
    {
        CheckThread();
        source.OnCompleted(continuation, state, token, flags);
        registrations++;
    }

    long Repeat(EndpointPlan plan, bool suspend, int count)
    {
        delay = suspend;
        long before = GC.GetAllocatedBytesForCurrentThread();
        for (int i = 0; i < count; i += Batch)
        {
            Reset();
            reads = calls = replies = registrations = resumes = 0;
            var connection = plan.ServeConnectionAsync(this);
            while (!connection.IsCompleted)
            {
                if (pending.IsEmpty || registrations != resumes + 1)
                    throw new InvalidOperationException("Expected a registered write");
                CheckReply(pending.Span);
                pending = default;
                resumes++;
                // The next write may register before SetResult returns.
                source.SetResult(true);
            }
            connection.GetAwaiter().GetResult();
            CheckThread();
            if (!pending.IsEmpty || calls != Batch || replies != Batch || registrations != resumes ||
                resumes != (suspend ? Batch : 0) || reads != (split ? 2 * Batch : readSize == int.MaxValue ? 1 : Batch))
                throw new InvalidDataException("Incomplete dispatch");
        }
        return GC.GetAllocatedBytesForCurrentThread() - before;
    }

    static void Measure(string name, int size, bool split = false, bool chunked = false, bool retained = false)
    {
        string framing = chunked ? "Transfer-Encoding: chunked" : $"Content-Length: {size}";
        string head = $"POST /echo HTTP/1.1\r\nHost: example.org\r\n{framing}\r\n\r\n";
        string[] bodies = [new('a', size), new('B', size)];
        var wire = new StringBuilder();
        for (int i = 0; i < Batch; i++)
        {
            string body = bodies[i & 1];
            wire.Append(head).Append(chunked ? $"{size:x}\r\n{body}\r\n0\r\n\r\n" : body);
        }
        // Keep each large request in one read. Small requests share a read with successors.
        int width = split ? head.Length + 1 : size == 4096 ? head.Length + size : int.MaxValue;
        byte[][] expected = [Encoding.ASCII.GetBytes(bodies[0]), Encoding.ASCII.GetBytes(bodies[1])];
        using var peer = new Suspended(Encoding.ASCII.GetBytes(wire.ToString()), width, split, expected,
            Encoding.ASCII.GetBytes($"Content-Length: {size}\r\n\r\n"));
        Endpoint route = retained
            ? Endpoint.Buffered("POST", "/echo", HeaderProjection.None, (req, _) =>
            {
                if (peer.Kept.IsEmpty) peer.Kept = req.Body;
                peer.CheckBody(req.Body.Span);
                return new(new HttpResponse(200, req.Body));
            })
            : Endpoint.Borrowed("POST", "/echo", EndpointField.None, req =>
            {
                peer.CheckBody(req.Body);
                return req.Echo();
            });
        var plan = new EndpointPlan(new() { MaxRequests = Batch }, [route]);
        const int count = 16384;
        long[] totals = [0, 0];
        for (int mode = 0; mode < 2; mode++) peer.Repeat(plan, mode == 1, 2048);
        for (int round = 0; round < 4; round++)
        for (int position = 0; position < 2; position++)
        {
            int mode = (round + position) & 1;
            totals[mode] += peer.Repeat(plan, mode == 1, count / 4);
            if (retained && !peer.Kept.Span.SequenceEqual(expected[0]))
                throw new InvalidDataException("Retained body changed");
        }
        Console.WriteLine($"{name},inline,{count},{totals[0]}");
        Console.WriteLine($"{name},suspended,{count},{totals[1]}");
    }

    static void Main()
    {
        Console.WriteLine("case,mode,n,allocated_bytes");
        Measure("empty", 0);
        Measure("fixed3", 3);
        Measure("fixed4096", 4096);
        Measure("split3", 3, split: true);
        Measure("chunked3", 3, chunked: true);
        Measure("retained3", 3, retained: true);
    }
}
