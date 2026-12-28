using System.Buffers;
using Http11;
using Simulation;

// #387. RFC 9112 §§7.1 and 8: the response is incomplete without the last
// chunk. The application catches the write failures and returns normally.
sealed class WriterRetryChecks(bool late) : TestConnection(
    "GET / HTTP/1.1\r\nHost: a\r\nConnection: TE\r\nTE: trailers\r\n\r\nGET /next HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8.ToArray())
{
    static readonly TimeSpan Budget = TimeSpan.FromMilliseconds(50);
    static readonly ReadOnlyMemory<byte> Chunk = "0123456789abcdef"u8.ToArray();
    static readonly ReadOnlyMemory<byte> Again = "again"u8.ToArray();
    readonly ManualClock clock = new() { HoldTimers = true };
    readonly IOException failure = new("Transport stopped before LF");
    int writes, flushes;

    public override void Flush() => flushes++;
    public override Task FlushAsync(CancellationToken token) { flushes++; return Task.CompletedTask; }
    public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
    {
        if (++writes != 4) return base.WriteAsync(bytes, token);
        // Head, size line, data, then the chunk's CRLF. Stream.WriteAsync
        // cannot report a short count. Accept CR before failing the call.
        if (!bytes.Span.SequenceEqual("\r\n"u8)) throw new InvalidDataException("Expected chunk suffix");
        if (!late)
        {
            output.Write(bytes.Span[..1]);
            return ValueTask.FromException(failure);
        }
        clock.Advance(Budget);
        return base.WriteAsync(bytes, token);
    }

    static async ValueTask<(bool Empty, int Accepted)> Retry(HttpResponseBody body, ReadOnlyMemory<byte> bytes)
    {
        try { await body.WriteAsync(bytes); }
        catch (InvalidOperationException e) when (e.GetType() == typeof(InvalidOperationException))
        {
            return (bytes.IsEmpty, 0);
        }
        return (bytes.IsEmpty, 1);
    }

    void CheckPrefix()
    {
        const string prefix = "Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n10\r\n0123456789abcdef\r";
        if (writes != 4 || flushes != 0 ||
            !ResponseWriterChecks.Reply(output.WrittenSpan, false, late ? prefix + "\n" : prefix).IsEmpty)
            throw new InvalidDataException("Unexpected transport activity or response prefix");
    }

    async Task Run(bool dataFirst)
    {
        string fault = late ? "late" : "error";
        string order = null;
        int requests = 0, producers = 0;
        var metrics = new ServerMetrics();
        var settings = new ServerOptions { TimeProvider = clock, WriteTimeout = Budget, Metrics = metrics };
        var reply = HttpResponse.Stream(async (body, token) =>
        {
            producers++;
            int first = 0;
            try { await body.WriteAsync(Chunk); }
            catch (IOException e) when (ReferenceEquals(e, failure)) { first = 1; }
            catch (OperationCanceledException e) when (e.CancellationToken == token && !token.IsCancellationRequested)
            {
                first = 2;
            }
            // Establish the fault from the transport and the clock before
            // testing the writer. The deadline timer has not fired.
            CheckPrefix();
            if (!token.CanBeCanceled || token.IsCancellationRequested || clock.Elapsed != (late ? Budget : TimeSpan.Zero))
                throw new InvalidDataException("Unexpected deadline or cancellation during write");
            var before = (writes, flushes);
            var a = await Retry(body, dataFirst ? Again : default);
            var b = await Retry(body, dataFirst ? default : Again);
            if (a.Empty == b.Empty || a.Empty == dataFirst) throw new InvalidDataException("Wrong retry order");
            order = a.Empty ? "empty" : "data";
            var (empty, data) = a.Empty ? (a.Accepted, b.Accepted) : (b.Accepted, a.Accepted);
            int extra = before == (writes, flushes) ? 0 : 1;
            Console.WriteLine($"writer-retry {fault} {order} {first} {empty} {data} {extra}");
            if (empty + data != 0) throw new InvalidDataException($"Accepted retry after {fault}");
            if (first != (late ? 2 : 1) || extra != 0) throw new InvalidDataException("Wrong failure or extra I/O");
        });
        reply.Trailers.Add(new("X-End", "ok"));
        try
        {
            await HttpServer.ServeConnectionAsync(this, settings, (_, _) =>
            {
                requests++;
                return ValueTask.FromResult(requests == 1 ? reply : new HttpResponse(204));
            });
            throw new InvalidDataException("Failed response completed");
        }
        catch (IOException e) when (!late && e.GetType() == typeof(IOException)) { }
        catch (OperationCanceledException) when (late) { }

        int tail = output.WrittenSpan.EndsWith("0\r\nX-End: ok\r\n\r\n"u8) ? 1 : 0;
        Console.WriteLine($"writer-end {fault} {order} {tail} {requests - 1} {metrics[ExchangeOutcome.TransportFailed]} {metrics[ExchangeOutcome.ResponseTimeout]}");
        CheckPrefix();
        if (requests != 1 || producers != 1 || order == null)
            throw new InvalidDataException("Advanced after failed segment");
        var expected = late ? ExchangeOutcome.ResponseTimeout : ExchangeOutcome.TransportFailed;
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            if (metrics[outcome] != (outcome == expected ? 1 : 0))
                throw new InvalidDataException($"Unexpected {outcome} count after {fault}");
    }

    public static async Task Check()
    {
        foreach (bool dataFirst in new[] { false, true })
        foreach (bool late in new[] { false, true })
        {
            using var stream = new WriterRetryChecks(late);
            await stream.Run(dataFirst);
        }
    }
}
