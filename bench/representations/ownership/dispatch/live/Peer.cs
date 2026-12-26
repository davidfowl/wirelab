#nullable enable
using System.Buffers.Text;
using System.Threading.Tasks.Sources;
using Http11;

// Single-use peer. Hold the final transport write until the driver releases it.
internal sealed class Peer(byte[] input, int readSize, byte[] expected, byte[] framing)
    : TestConnection(input, readSize), IValueTaskSource
{
    readonly int owner = Environment.CurrentManagedThreadId;
    readonly int expectedReads = readSize == int.MaxValue ? 1 : 2;
    readonly int inputLength = input.Length;
    bool Separate => expected.Length == 8140;
    ManualResetValueTaskSourceCore<bool> source;
    Task? connection;
    ReadOnlyMemory<byte> pending;
    DateTimeOffset stamp;
    int reads, received, writes, registrations, resumes;

    void CheckThread()
    {
        if (Environment.CurrentManagedThreadId != owner) throw new InvalidOperationException("Thread changed");
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        if (writes != 0 || ++reads > expectedReads) throw new InvalidDataException("Unexpected refill");
        int n = Read(buffer.Span);
        received += n;
        return new(n);
    }

    ReadOnlySpan<byte> CheckHead(ReadOnlySpan<byte> bytes, bool first)
    {
        var prefix = "HTTP/1.1 200 OK\r\nDate: "u8;
        if (!bytes.StartsWith(prefix) ||
            !Utf8Parser.TryParse(bytes[prefix.Length..], out DateTimeOffset date, out int n, 'R') || n != 29 ||
            (!first && stamp != date)) throw new InvalidDataException("Status or date");
        stamp = date;
        bytes = bytes[(prefix.Length + n)..];
        if (!bytes.StartsWith(framing)) throw new InvalidDataException("Response framing");
        return bytes[framing.Length..];
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        CheckThread();
        token.ThrowIfCancellationRequested();
        if (reads != expectedReads || received != inputLength || ++writes > (Separate ? 2 : 1))
            throw new InvalidDataException("Unexpected write");
        var bytes = buffer.Span;
        if (writes == 1)
        {
            bytes = CheckHead(bytes, true);
            if (Separate)
            {
                if (!bytes.IsEmpty) throw new InvalidDataException("Expected separate body");
                return ValueTask.CompletedTask;
            }
        }
        if (!bytes.SequenceEqual(expected)) throw new InvalidDataException("Echo");
        pending = buffer;
        return new(this, source.Version);
    }

    ValueTaskSourceStatus IValueTaskSource.GetStatus(short token)
    {
        CheckThread();
        return source.GetStatus(token);
    }

    void IValueTaskSource.OnCompleted(Action<object?> continuation, object? state, short token,
        ValueTaskSourceOnCompletedFlags flags)
    {
        CheckThread();
        source.OnCompleted(continuation, state, token, flags);
        registrations++;
    }

    void IValueTaskSource.GetResult(short token)
    {
        CheckThread();
        source.GetResult(token);
        resumes++;
    }

    public void Start(EndpointPlan plan)
    {
        CheckThread();
        if (reads != 0) throw new InvalidOperationException("Peer already used");
        connection = plan.ServeConnectionAsync(this);
        Check();
    }

    public void Check()
    {
        CheckThread();
        if (connection is not { IsCompleted: false } || registrations != 1 || resumes != 0 ||
            writes != (Separate ? 2 : 1)) throw new InvalidOperationException("Expected one suspended write");
        var body = Separate ? pending.Span : CheckHead(pending.Span, false);
        if (!body.SequenceEqual(expected)) throw new InvalidDataException("Held echo changed");
    }

    public void Finish()
    {
        Check();
        pending = default;
        source.SetResult(true);
        if (!connection!.IsCompleted || resumes != 1) throw new InvalidOperationException("Dispatch did not resume");
        connection.GetAwaiter().GetResult();
        connection = null;
        source = default;
    }
}
