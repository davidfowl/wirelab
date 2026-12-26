using Http11;
using Simulation;

static class WriteClock
{
    sealed class Peer(Action onPayload) : TestConnection(
        "GET / HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n"u8.ToArray())
    {
        public override ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token)
        {
            if (bytes.Span.SequenceEqual("x"u8)) onPayload();
            return base.WriteAsync(bytes, token);
        }
    }

    // Hold timer delivery. Only elapsed time can expire the write.
    public static async Task CheckAsync()
    {
        var limit = TimeSpan.FromSeconds(1);
        foreach (bool duringWrite in new[] { false, true })
        foreach (int offset in new[] { -1, 0, 1 })
        {
            var clock = new ManualClock { HoldTimers = true };
            var elapsed = limit + TimeSpan.FromTicks(offset);
            bool sent = false;
            using var peer = new Peer(() =>
            {
                sent = true;
                if (duringWrite) clock.Advance(elapsed);
            });
            using var local = new CancellationTokenSource();
            var metrics = new ServerMetrics();
            var options = new ServerOptions { TimeProvider = clock, WriteTimeout = limit, Metrics = metrics };

            async ValueTask Produce(HttpResponseBody output, CancellationToken token)
            {
                if (!duringWrite) clock.Advance(elapsed);
                await output.WriteAsync("x"u8.ToArray(), local.Token);
            }

            try
            {
                await HttpServer.ServeConnectionAsync(peer, options,
                    (_, _) => ValueTask.FromResult(HttpResponse.Stream(Produce, contentLength: 1)));
            }
            catch (OperationCanceledException) when (offset >= 0) { }

            if (sent != (duringWrite || offset < 0))
                throw new InvalidDataException("Wrong payload admission");
            var expected = offset < 0 ? ExchangeOutcome.Completed : ExchangeOutcome.ResponseTimeout;
            foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
                if (metrics[outcome] != (outcome == expected ? 1 : 0))
                    throw new InvalidDataException($"During write={duringWrite}, offset={offset}. Expected {expected}, got {metrics[outcome]} {outcome}");
        }
        Console.WriteLine("Per-write token preserved the write deadline at -1, 0 and +1 ticks.");
    }
}
