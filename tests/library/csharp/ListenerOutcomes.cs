using System.Net.Sockets;
using Http11;

// #10. The same three one-worker runs as Blood and Rattle (spec/SHUTDOWN.md).
// The driver waits for each report before sending the next request. This makes
// changes to public counters unambiguous even without per-request callbacks.
sealed class ListenerOutcomes
{
    readonly TaskCompletionSource cancelled = new(TaskCreationOptions.RunContinuationsAsynchronously);
    volatile bool held;

    async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
    {
        switch (request.Path)
        {
            case "/invalid": return new HttpResponse(99);
            case "/ok": return HttpResponse.Text("ok");
            case "/hold":
                held = true;
                Console.WriteLine("entered");
                try { await Task.Delay(Timeout.Infinite, token); }
                catch (OperationCanceledException) when (token.IsCancellationRequested)
                {
                    cancelled.SetResult();
                    throw;
                }
                throw new InvalidOperationException("Hold ended without cancellation");
            default: throw new InvalidDataException("Unexpected route");
        }
    }

    public async Task Run(string[] args)
    {
        if (args is not [var port, "1", var grace, _, var head, var body, var write, var handoff, var memory])
            throw new ArgumentException("Expected the single-worker listener profile");
        static TimeSpan Milliseconds(string value) => TimeSpan.FromMilliseconds(int.Parse(value));
        var metrics = new ServerMetrics();
        var options = new ServerOptions
        {
            Port = int.Parse(port), MaxConnections = 1, Metrics = metrics,
            ShutdownTimeout = Milliseconds(grace), HeaderTimeout = Milliseconds(head),
            BodyTimeout = Milliseconds(body), WriteTimeout = Milliseconds(write),
            HandoffTimeout = Milliseconds(handoff), MaxBodyBytes = 4, MaxBufferedBodyBytes = long.Parse(memory)
        };
        var outcomes = Enum.GetValues<ExchangeOutcome>();
        var reported = new long[outcomes.Length];
        using var stop = new CancellationTokenSource();
        var listener = HttpServer.ListenGracefullyAsync(options, Handle, stop.Token);
        // The owned listener binds before its first asynchronous wait.
        if (listener.IsCompleted)
        {
            try { await listener; }
            catch (SocketException error) when (error.SocketErrorCode == SocketError.AddressAlreadyInUse)
            {
                if (outcomes.Any(outcome => metrics[outcome] != 0))
                    throw new InvalidDataException("Exchange counted before bind");
                Console.WriteLine("unbound");
                ReportListener();
                return;
            }
            throw new InvalidDataException("Listener stopped before startup");
        }

        Console.WriteLine("ready");
        var command = Task.Run(Console.ReadLine);
        while (!command.IsCompleted && !listener.IsCompleted)
        {
            ReportExchanges();
            await Task.Delay(5);
        }
        if (listener.IsCompleted) throw new InvalidDataException($"Unexpected listener exit {await listener}");
        if (await command != "stop") throw new InvalidDataException("Expected stop");
        stop.Cancel();
        var result = await listener;
        // The server can finish waiting before the handler resumes.
        if (held) await cancelled.Task.WaitAsync(TimeSpan.FromSeconds(5));
        ReportExchanges();
        Console.WriteLine($"stopped {result}");
        foreach (var outcome in outcomes)
            if (outcome != ExchangeOutcome.HandlerTimeout)
                Console.WriteLine($"total {outcome} {metrics[outcome]}");
        ReportListener();

        void ReportExchanges()
        {
            foreach (var outcome in outcomes)
            {
                long count = metrics[outcome];
                while (reported[(int)outcome] < count)
                {
                    Console.WriteLine(outcome);
                    reported[(int)outcome]++;
                }
            }
        }

        void ReportListener()
        {
            // These two C# buckets have no equivalent in the shared totals.
            if (metrics[ExchangeOutcome.HandlerTimeout] != 0 || metrics.ListenerCount(ListenerOutcome.Cancelled) != 0)
                throw new InvalidDataException("Unexpected handler timeout or immediate stop");
            Console.WriteLine($"listener {metrics.ListenerCount(ListenerOutcome.Drained)} " +
                $"{metrics.ListenerCount(ListenerOutcome.TimedOut)} {metrics.ListenerCount(ListenerOutcome.Failed)}");
        }
    }
}
