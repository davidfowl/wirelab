using System.Net;
using System.Net.Sockets;
using Http11;

using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
var token = limit.Token;
using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var address = (IPEndPoint)listener.LocalEndpoint;
var clock = new FaultClock();
var metrics = new ServerMetrics();
int reports = 0;
Exception? observed = null;
using var closed = new ManualResetEventSlim();
var options = new ServerOptions
{
    MaxConnections = 1, MaxConnectionsPerAddress = 1, Metrics = metrics,
    TimeProvider = clock, AcceptRetryDelay = FaultClock.Retry,
    ConnectionError = error =>
    {
        observed = error;
        Interlocked.Increment(ref reports);
        closed.Wait(token); // The peer must see EOF even while the reporter is blocked.
        throw new InvalidOperationException("reporter");
    }
};
using var stop = new CancellationTokenSource();
var host = HttpServer.ListenGracefullyAsync(listener.Server, options,
    (_, _) => ValueTask.FromResult(new HttpResponse(204)), stop.Token);
try
{
    clock.Arm();
    using (var failed = new TcpClient())
    {
        await failed.ConnectAsync(address, token);
        if (await failed.GetStream().ReadAsync(new byte[1], token) != 0)
            throw new InvalidDataException("failed peer received data");
        closed.Set();
    }

    using var next = new TcpClient();
    await next.ConnectAsync(address, token);
    var stream = next.GetStream();
    await stream.WriteAsync("GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8.ToArray(), token);
    var prefix = "HTTP/1.1 204 \r\nDate: "u8.ToArray();
    var suffix = "\r\nConnection: close\r\n\r\n"u8.ToArray();
    var response = new byte[prefix.Length + 29 + suffix.Length];
    await stream.ReadExactlyAsync(response, token);
    if (!response.AsSpan().StartsWith(prefix) || !response.AsSpan().EndsWith(suffix) ||
        await stream.ReadAsync(new byte[1], token) != 0)
        throw new InvalidDataException("replacement peer did not receive one complete 204");
}
finally
{
    closed.Set();
    stop.Cancel();
    if (await host.WaitAsync(token) != ShutdownResult.Drained || !listener.Server.IsBound)
        throw new InvalidDataException("borrowed listener did not drain");
}

// One end-of-run observation. The timing of each counter change is unknown.
Console.WriteLine($"{reports} {clock.Retries} {metrics[ExchangeOutcome.Completed]}");
if (reports != 1 || observed != clock.Fault || clock.Retries != 0 ||
    Enum.GetValues<ExchangeOutcome>().Any(o => metrics[o] != (o == ExchangeOutcome.Completed ? 1 : 0)))
    throw new InvalidDataException($"reports={reports}, injected={observed == clock.Fault}, retries={clock.Retries}");


sealed class FaultClock : TimeProvider
{
    internal static readonly TimeSpan Retry = TimeSpan.FromMilliseconds(317);
    internal readonly Exception Fault = new OutOfMemoryException("test session timer");
    internal int Retries;
    int armed;
    internal void Arm() => Volatile.Write(ref armed, 1);

    public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period)
    {
        // The host shutdown timer exists before Arm. The next disabled timer
        // belongs to RunSessionAsync, after slot and address admission.
        if (dueTime == Timeout.InfiniteTimeSpan && Interlocked.Exchange(ref armed, 0) != 0)
            throw Fault;
        if (dueTime == Retry) Interlocked.Increment(ref Retries);
        return base.CreateTimer(callback, state, dueTime, period);
    }
}
