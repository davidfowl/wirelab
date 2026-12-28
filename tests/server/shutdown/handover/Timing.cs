using System.Net;
using System.Net.Sockets;
using Http11;
using Simulation;

internal static class Timing
{
    // Only the watchdog is real time. Deliberately use unequal intervals
    // so an early start or a second grace period changes the outcome.
    static readonly TimeSpan Watchdog = TimeSpan.FromSeconds(10);
    static readonly TimeSpan Preparation = TimeSpan.FromMilliseconds(40);
    static readonly TimeSpan Grace = TimeSpan.FromMilliseconds(100);

    public static async Task CheckAsync()
    {
        await BeforeAccept();
        await Idle();
        foreach (var refusal in Enum.GetValues<Refusal>())
        {
            await RefusedTimer(refusal, rearm: false);
            await RefusedTimer(refusal, rearm: true);
            await HoldHandler(null, refuseGrace: refusal);
        }
        await HoldHandler(null); // Preparation expires by itself.
        await HoldHandler(20);   // The operator stops during preparation.
        await HoldHandler(60);   // The operator stops after preparation expired.
        await HoldHandler(null, earlyWake: true); // 40 ms preparation + 100 ms grace.
        await HoldHandler(20, earlyWake: true);   // 20 ms before host stop + 100 ms grace.
        Console.WriteLine("Handover setup, idle exit and single grace deadline passed.");
    }

    sealed class FailedClock : TimeProvider
    {
        public override long GetTimestamp() => throw new InvalidOperationException("clock setup");
    }

    static ValueTask<HttpResponse> Unexpected(HttpRequest request, CancellationToken token) =>
        throw new InvalidOperationException("unexpected dispatch");

    static async Task BeforeAccept()
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var queued = new TcpClient(AddressFamily.InterNetwork);
        await queued.ConnectAsync((IPEndPoint)listener.LocalEndpoint).WaitAsync(Watchdog);

        Task<ShutdownResult> Start(TimeSpan interval, bool preparing = false, bool stopping = false,
            TimeProvider? clock = null) =>
            HttpServer.ListenGracefullyAsync(listener.Server,
                new ServerOptions { MaxConnections = 1, TimeProvider = clock ?? TimeProvider.System },
                Unexpected, new CancellationToken(preparing), interval, new CancellationToken(stopping));

        foreach (var interval in new[] { Timeout.InfiniteTimeSpan, TimeSpan.Zero,
                     TimeSpan.FromTicks(TimeSpan.TicksPerMillisecond - 1),
                     TimeSpan.FromMilliseconds((long)int.MaxValue + 1) })
        {
            try { await Start(interval).WaitAsync(Watchdog); }
            catch (ArgumentOutOfRangeException) { continue; }
            throw new InvalidDataException("Invalid preparation interval accepted");
        }

        try
        {
            await Start(Preparation, clock: new FailedClock()).WaitAsync(Watchdog);
            throw new InvalidDataException("Listener hid a setup failure");
        }
        catch (InvalidOperationException e) when (e.Message == "clock setup") { }

        if (await Start(TimeSpan.FromMilliseconds(1), preparing: true).WaitAsync(Watchdog) != ShutdownResult.Drained ||
            await Start(TimeSpan.FromMilliseconds(int.MaxValue), stopping: true).WaitAsync(Watchdog) != ShutdownResult.Drained ||
            await Start(Preparation, preparing: true, stopping: true).WaitAsync(Watchdog) != ShutdownResult.Drained)
            throw new InvalidDataException("Already cancelled listener did not drain");

        // All calls borrowed the same listener with the same client waiting.
        using var accepted = await listener.AcceptSocketAsync().WaitAsync(Watchdog);
        if (!queued.Client.LocalEndPoint!.Equals(accepted.RemoteEndPoint))
            throw new InvalidDataException("Original queued peer was lost");
    }

    static async Task Idle()
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var prepare = new CancellationTokenSource();
        var options = new ServerOptions { MaxConnections = 2, TimeProvider = new ManualClock() };
        var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, Unexpected,
            prepare.Token, Preparation, CancellationToken.None);
        prepare.Cancel();
        // No clock advance. Pending accepts must retire without a timer firing.
        if (await serving.WaitAsync(Watchdog) != ShutdownResult.Drained)
            throw new InvalidDataException("Idle listener exceeded grace");
    }

    enum Refusal { Throw, ReturnFalse }

    sealed class RefusingClock(ManualClock clock, TimeSpan refused, Refusal refusal) : TimeProvider
    {
        public string Message => refusal == Refusal.Throw ? "cannot arm" : "Listener timer refused to arm.";

        public async Task ExpectFailure(Task<ShutdownResult> serving)
        {
            try { await serving.WaitAsync(Watchdog); }
            catch (InvalidOperationException e) when (e.Message == Message) { return; }
            throw new InvalidDataException($"Listener hid timer refusal at {refused}");
        }

        public override long GetTimestamp() => clock.GetTimestamp();
        public override long TimestampFrequency => clock.TimestampFrequency;

        public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period) =>
            new TimerWrapper(clock.CreateTimer(callback, state, dueTime, period), refused, refusal);

        sealed class TimerWrapper(ITimer timer, TimeSpan refused, Refusal refusal) : ITimer
        {
            public bool Change(TimeSpan due, TimeSpan period)
            {
                if (due != refused) return timer.Change(due, period);
                if (refusal == Refusal.Throw) throw new InvalidOperationException("cannot arm");
                return false;
            }

            public void Dispose() => timer.Dispose();
            public ValueTask DisposeAsync() => timer.DisposeAsync();
        }
    }

    static async Task RefusedTimer(Refusal refusal, bool rearm)
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var pause = new CancellationTokenSource();
        using var peer = new TcpClient(AddressFamily.InterNetwork);
        await peer.ConnectAsync((IPEndPoint)listener.LocalEndpoint).WaitAsync(Watchdog);
        var clock = new ManualClock();
        var early = TimeSpan.FromMilliseconds(10);
        var refusing = new RefusingClock(clock, rearm ? Preparation - early : Preparation, refusal);
        var options = new ServerOptions
        {
            MaxConnections = 1,
            HeaderTimeout = Watchdog * 2,
            TimeProvider = refusing
        };
        var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, Unexpected,
            pause.Token, Preparation, CancellationToken.None);
        using var timeout = new CancellationTokenSource(Watchdog);
        while (listener.Pending()) await Task.Delay(1, timeout.Token);
        async Task ExpectClose()
        {
            // The manual clock cannot expire the RFC 9112 §9.6 drain.
            // Require the server's FIN first, then let it observe ours.
            if (await peer.GetStream().ReadAsync(new byte[1], timeout.Token) != 0)
                throw new InvalidDataException("Silent peer received a reply");
            peer.Dispose();
        }

        if (rearm)
        {
            // The prepare caller has already returned. Never let the
            // exception escape on the timer thread or lose the stop.
            pause.Cancel();
            clock.Advance(early);
            clock.FireEarly(Preparation);
            await ExpectClose();
            await refusing.ExpectFailure(serving);
            return;
        }
        try
        {
            pause.Cancel();
            throw new InvalidDataException("The clock failure was hidden");
        }
        catch (AggregateException e) when (e.InnerExceptions is [InvalidOperationException error] &&
                                           error.Message == refusing.Message) { }
        await ExpectClose();
        if (await serving.WaitAsync(Watchdog) != ShutdownResult.Drained)
            throw new InvalidDataException("Timer refusal must start shutdown immediately");
    }

    static async Task HoldHandler(int? stopAtMs, bool earlyWake = false, Refusal? refuseGrace = null)
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var prepare = new CancellationTokenSource();
        using var stop = new CancellationTokenSource();
        var clock = new ManualClock { HoldTimers = false };
        var refusing = refuseGrace is Refusal refusal ? new RefusingClock(clock, Grace, refusal) : null;
        var metrics = new ServerMetrics();
        var options = new ServerOptions
        {
            MaxConnections = 1, ShutdownTimeout = Grace, Metrics = metrics,
            DrainTimeout = Watchdog, // Keep the transport drain distinct from the rejected grace timer.
            TimeProvider = refusing is null ? clock : refusing
        };
        var entered = new TaskCompletionSource<CancellationToken>(TaskCreationOptions.RunContinuationsAsynchronously);

        async ValueTask<HttpResponse> Hold(HttpRequest request, CancellationToken token)
        {
            entered.SetResult(token);
            await Task.Delay(Timeout.InfiniteTimeSpan, token);
            throw new InvalidOperationException("unreachable");
        }

        var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, Hold,
            prepare.Token, Preparation, stop.Token);
        using var client = new TcpClient(AddressFamily.InterNetwork);
        await client.ConnectAsync((IPEndPoint)listener.LocalEndpoint).WaitAsync(Watchdog);
        await client.GetStream().WriteAsync("GET / HTTP/1.1\r\nHost: a\r\n\r\n"u8.ToArray());
        var token = await entered.Task.WaitAsync(Watchdog);

        prepare.Cancel();
        clock.Advance(TimeSpan.FromMilliseconds(10));
        if (earlyWake) clock.FireEarly(Preparation);
        prepare.Cancel();
        // When grace cannot start, preparation expiry must cancel the
        // handler immediately and report the error only after it settles.
        var deadline = refusing is null ? Preparation + Grace : Preparation;
        if (stopAtMs is int ms)
        {
            var at = TimeSpan.FromMilliseconds(ms);
            clock.Advance(at - clock.Elapsed);
            stop.Cancel();
            clock.Advance(TimeSpan.FromMilliseconds(10));
            stop.Cancel();
            if (at < Preparation) deadline = at + Grace;
        }

        var tick = TimeSpan.FromTicks(1);
        clock.Advance(deadline - clock.Elapsed - tick);
        if (token.IsCancellationRequested || serving.IsCompleted)
            throw new InvalidDataException($"Grace expired before {deadline}");
        clock.Advance(tick);
        if (!token.IsCancellationRequested)
            throw new InvalidDataException($"Expected cancellation at {deadline}");
        if (refusing != null)
        {
            await refusing.ExpectFailure(serving);
            if (metrics[ExchangeOutcome.Cancelled] != 1)
                throw new InvalidDataException("Listener failed before the cancelled exchange settled");
        }
        else if (await serving.WaitAsync(Watchdog) != ShutdownResult.TimedOut)
            throw new InvalidDataException($"Expected grace timeout at {deadline}");
    }
}
