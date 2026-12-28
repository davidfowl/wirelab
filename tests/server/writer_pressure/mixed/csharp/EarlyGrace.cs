using Http11;
using System.Net;
using System.Net.Sockets;

// A one-shot timer can wake before its requested delay. Only elapsed time
// since stop counts towards grace, even across successive early callbacks.
sealed class EarlyGrace : TimeProvider
{
    readonly Dictionary<Alarm, TimeSpan> armed = [];
    long now;
    public override long TimestampFrequency => TimeSpan.TicksPerSecond;
    public override long GetTimestamp() => Volatile.Read(ref now);

    public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period)
    {
        var alarm = new Alarm(this, callback, state);
        alarm.Change(dueTime, period);
        return alarm;
    }

    sealed class Alarm(EarlyGrace clock, TimerCallback callback, object? state) : ITimer
    {
        public bool Change(TimeSpan dueTime, TimeSpan period)
        {
            if (period != Timeout.InfiniteTimeSpan) throw new NotSupportedException("Expected a one-shot timer.");
            lock (clock.armed)
            {
                if (dueTime == Timeout.InfiniteTimeSpan) clock.armed.Remove(this);
                else clock.armed[this] = dueTime;
            }
            return true;
        }

        internal void Fire() => callback(state);
        public void Dispose() { lock (clock.armed) clock.armed.Remove(this); }
        public ValueTask DisposeAsync() { Dispose(); return default; }
    }

    void Wake(int expectedDelayMs, double elapsedMs)
    {
        // Header and handler timers have much longer delays. Consume each
        // arm before firing so the next wake requires an explicit rearm.
        Alarm alarm;
        lock (armed)
        {
            alarm = armed.Single(pair => pair.Value == TimeSpan.FromMilliseconds(expectedDelayMs)).Key;
            armed.Remove(alarm);
        }
        Volatile.Write(ref now, TimeSpan.FromMilliseconds(elapsedMs).Ticks);
        alarm.Fire();
    }

    public static async Task Run()
    {
        var clock = new EarlyGrace();
        var options = new ServerOptions { TimeProvider = clock, MaxConnections = 2, ShutdownTimeout = TimeSpan.FromSeconds(1) };
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var stop = new CancellationTokenSource();
        var entered = new TaskCompletionSource<CancellationToken>(TaskCreationOptions.RunContinuationsAsynchronously);
        var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, async (_, token) =>
        {
            entered.SetResult(token);
            await Task.Delay(Timeout.Infinite, token);
            return new HttpResponse(200);
        }, stop.Token);

        using var peer = new TcpClient();
        await peer.ConnectAsync((IPEndPoint)listener.LocalEndpoint);
        await peer.GetStream().WriteAsync("GET /ok HTTP/1.1\r\nHost: localhost\r\n\r\n"u8.ToArray());
        var watchdog = TimeSpan.FromSeconds(5);
        var handler = await entered.Task.WaitAsync(watchdog);
        stop.Cancel();
        foreach (var (delay, elapsed) in new[] { (1000, 750d), (250, 999.5) })
        {
            clock.Wake(delay, elapsed);
            if (handler.IsCancellationRequested || serving.IsCompleted)
                throw new InvalidOperationException($"Grace ended early at {elapsed} ms.");
        }
        clock.Wake(1, 1000);
        if (await serving.WaitAsync(watchdog) != ShutdownResult.TimedOut || !handler.IsCancellationRequested)
            throw new InvalidOperationException("Expected cancellation at the full grace deadline.");
    }
}
