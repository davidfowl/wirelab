using System.Net;
using System.Net.Sockets;
using Http11;

// #10, #89. Observe the public task and the two independent sets of counters.
static class ListenerStopChecks
{
    static readonly TimeSpan Watchdog = TimeSpan.FromSeconds(10);

    static ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token) => new(new HttpResponse(204));

    static async Task Served(IPEndPoint address, int status = 204)
    {
        using var client = new TcpClient();
        await client.ConnectAsync(address);
        await client.GetStream().WriteAsync("GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"u8.ToArray());
        using var reader = new StreamReader(client.GetStream());
        string reply = await reader.ReadToEndAsync();
        if (!reply.StartsWith($"HTTP/1.1 {status} ")) throw new InvalidDataException($"Unexpected reply {reply}");
    }

    // The first timer belongs to the outer handover. Fail its disposal
    // after the inner graceful stop has already returned Drained.
    sealed class CleanupClock : TimeProvider
    {
        public readonly Exception Failure = new IOException("Handover timer disposal");
        int created;

        public override ITimer CreateTimer(TimerCallback callback, object state, TimeSpan dueTime, TimeSpan period)
        {
            var timer = System.CreateTimer(callback, state, dueTime, period);
            return Interlocked.Increment(ref created) == 1 ? new FailingTimer(timer, Failure) : timer;
        }

        sealed class FailingTimer(ITimer timer, Exception failure) : ITimer
        {
            public bool Change(TimeSpan dueTime, TimeSpan period) => timer.Change(dueTime, period);
            public void Dispose() => timer.Dispose();
            public async ValueTask DisposeAsync()
            {
                await timer.DisposeAsync();
                throw failure;
            }
        }
    }

    public static async Task Check()
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        var address = (IPEndPoint)listener.LocalEndpoint;
        var metrics = new ServerMetrics();
        var options = new ServerOptions { MaxConnections = 2, Metrics = metrics, Port = address.Port };
        Console.WriteLine("trace \"listener outcomes\"\n  from scenario 1 seed 0\n  expect holds");
        int tick = 0;
        void CheckCounts(string name, int drained, int cancelled, int failed, int completed, int errors = 0)
        {
            long d = metrics.ListenerCount(ListenerOutcome.Drained);
            long c = metrics.ListenerCount(ListenerOutcome.Cancelled);
            long f = metrics.ListenerCount(ListenerOutcome.Failed);
            long apps = metrics[ExchangeOutcome.ApplicationFailed];
            Console.WriteLine($"  {name}({d}, {c}, {f}, {apps}) {++tick}");
            if ((d, c, f, apps) != (drained, cancelled, failed, errors) ||
                metrics[ExchangeOutcome.Completed] != completed ||
                metrics.ListenerCount(ListenerOutcome.TimedOut) != 0 ||
                Enum.GetValues<ExchangeOutcome>().Sum(outcome => metrics[outcome]) != completed + errors)
                throw new InvalidDataException($"Unexpected listener or exchange counts at {name}");
        }

        using var limit = new CancellationTokenSource(Watchdog);
        foreach (bool graceful in new[] { false, true })
        {
            try
            {
                if (graceful) await HttpServer.ListenGracefullyAsync(options, Handle, limit.Token);
                else await HttpServer.ListenAsync(options, Handle, limit.Token);
                throw new InvalidDataException("Bound an occupied port");
            }
            catch (SocketException error) when (error.SocketErrorCode == SocketError.AddressAlreadyInUse) { }
        }
        CheckCounts("occupied", 0, 0, 2, 0);

        foreach (bool graceful in new[] { false, true })
        {
            using var stop = new CancellationTokenSource();
            Task running = graceful
                ? HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token)
                : HttpServer.ListenAsync(listener.Server, options, Handle, stop.Token);
            await Served(address).WaitAsync(Watchdog);
            if (running.IsCompleted) throw new InvalidDataException("The listener ended by itself");
            stop.Cancel();
            Exception error = null;
            try { await running.WaitAsync(Watchdog); }
            catch (Exception caught) { error = caught; }
            if (graceful ? error != null || ((Task<ShutdownResult>)running).Result != ShutdownResult.Drained
                         : error is not OperationCanceledException cancelled || cancelled.CancellationToken != stop.Token || !running.IsCanceled)
                throw new InvalidDataException($"Stopping {(graceful ? "gracefully" : "at once")} ended with {error?.GetType().Name ?? "no error"}");
            if (graceful) CheckCounts("graceful", 1, 1, 2, 2);
            else CheckCounts("immediate", 0, 1, 2, 1);
        }

        using var prepare = new CancellationTokenSource();
        using var shutdown = new CancellationTokenSource();
        RequestHandler fail = (_, _) => throw new InvalidOperationException("handler failed");
        var host = HttpServer.ListenGracefullyAsync(listener.Server, options, fail, prepare.Token, Watchdog, shutdown.Token);
        await Served(address, 500).WaitAsync(Watchdog);
        CheckCounts("handler", 1, 1, 2, 2, 1);
        prepare.Cancel();
        shutdown.Cancel();
        if (await host.WaitAsync(Watchdog) != ShutdownResult.Drained) throw new InvalidDataException("Handover failed");
        CheckCounts("handover", 2, 1, 2, 2, 1);

        if (await HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, prepare.Token, Watchdog, default)
            != ShutdownResult.Drained) throw new InvalidDataException("Pre-cancelled handover did not drain");
        CheckCounts("preempted", 3, 1, 2, 2, 1);

        var clock = new CleanupClock();
        using var stopNow = new CancellationTokenSource();
        var failing = HttpServer.ListenGracefullyAsync(listener.Server, options with { TimeProvider = clock },
            Handle, default, Watchdog, stopNow.Token);
        stopNow.Cancel();
        try
        {
            await failing.WaitAsync(Watchdog);
            throw new InvalidDataException("Lost the timer disposal error");
        }
        catch (IOException error) when (error == clock.Failure) { }
        CheckCounts("cleanup", 3, 1, 3, 2, 1);
    }
}
