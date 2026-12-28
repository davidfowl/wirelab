using Http11;
using System.Text;

// A stream can report success even if its token was cancelled while it held
// the memory. Preload a successor so a read cannot accidentally enforce the rule.
sealed class ResponseDeadlineChecks(byte[] request, int stopAt, CancellationTokenSource stop, bool expire)
    : TestConnection(request)
{
    int writes;

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
    {
        if (++writes != stopAt) return;
        if (expire)
        {
            var signalled = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            using var registration = token.Register(() => signalled.TrySetResult());
            await signalled.Task.WaitAsync(TimeSpan.FromSeconds(5));
        }
        else stop.Cancel();
        // Intentionally return normally. The application cannot undo this write.
    }

    public static async Task Check()
    {
        int tests = 0;
        foreach (var (kind, segments) in new[] {
            ("head", 1), ("combined", 1), ("large", 2), ("trailers", 3),
            ("stream", 5), ("generated", 3), ("continue", 1)
        })
        foreach (bool expire in new[] { false, true })
        for (int at = 1; at <= segments; at++)
        {
            var first = kind == "continue"
                ? "POST / HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\nContent-Length: 1\r\n\r\nx"
                : (kind == "head" ? "HEAD" : "GET") + " / HTTP/1.1\r\nHost: a\r\nConnection: TE\r\nTE: trailers\r\n\r\n";
            var input = Encoding.ASCII.GetBytes(first + "GET /next HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n");
            using var stop = new CancellationTokenSource();
            using var stream = new ResponseDeadlineChecks(input, at, stop, expire);
            int requests = 0, producers = 0;
            var timeout = expire ? TimeSpan.FromMilliseconds(100) : TimeSpan.FromSeconds(5);
            var metrics = new ServerMetrics();
            var settings = new ServerOptions { WriteTimeout = timeout, BodyTimeout = timeout, Metrics = metrics };
            var reply = kind is "stream" or "generated"
                ? HttpResponse.Stream((body, _) =>
                {
                    producers++;
                    return kind == "stream" ? body.WriteAsync("abc"u8.ToArray())
                        : body.WriteAsync(3, span => { "abc"u8.CopyTo(span); return 3; });
                })
                : new HttpResponse(200, new byte[kind == "large" ? 65536 : 3]);
            if (kind == "trailers") reply.Trailers.Add(new("X-End", "done"));
            try
            {
                await HttpServer.ServeConnectionAsync(stream, settings, (_, _) =>
                {
                    requests++;
                    return ValueTask.FromResult(reply);
                }, stop.Token);
                throw new InvalidDataException($"Accepted late {kind} write {at}");
            }
            catch (OperationCanceledException)
            {
                if (stream.writes != at || requests != (kind == "continue" ? 0 : 1) ||
                    producers != (at > 1 && kind is ("stream" or "generated") ? 1 : 0))
                    throw new InvalidDataException($"Advanced after {kind} write {at}, timer={expire}");
            }
            // #19 can cancel a successor before dispatch even if the late
            // response was recorded as complete. Check the first outcome too.
            var expected = !expire ? ExchangeOutcome.Cancelled :
                kind == "continue" ? ExchangeOutcome.BodyTimeout : ExchangeOutcome.ResponseTimeout;
            foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
                if (metrics[outcome] != (outcome == expected ? 1 : 0))
                    throw new InvalidDataException(
                        $"Late {kind} write {at}, timer={expire}: {outcome}={metrics[outcome]}, expected only {expected}");
            tests++;
        }
        Console.WriteLine($"{tests} late response completions stopped before further work");
        await WriterRetryChecks.Check();
    }
}
