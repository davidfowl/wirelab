using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;
using Http11;

await Pending.CheckAsync();
var clock = new Clock();
var age = TimeSpan.FromSeconds(2);
foreach (var (low, drain, refuse, samples, lifetime) in new[]
{
    (800u, 800u, 950u, 3u, age), (600u, 950u, 950u, 3u, age), (600u, 800u, 1001u, 3u, age),
    (600u, 800u, 950u, 0u, age), (600u, 800u, 950u, 65536u, age), (600u, 800u, 950u, 3u, TimeSpan.Zero)
})
{
    try { _ = new AdmissionPressure(low, drain, refuse, samples, lifetime); }
    catch (ArgumentException) { continue; }
    throw new InvalidDataException("Accepted invalid pressure settings");
}
var pressure = new AdmissionPressure(600, 800, 950, 3, age, clock);
var budget = new RequestBodyBudget(8);
var metrics = new ServerMetrics();
var options = new ServerOptions
{
    AdmissionPressure = pressure, MaxConnections = 8, BodyBudget = budget, MaxBodyBytes = 4,
    ContinueOnRead = true, Metrics = metrics
};
int callbacks = 0;
var plan = new EndpointPlan(options, [
    Endpoint.FixedText("GET", "/", "ok"),
    Endpoint.Buffered("POST", "/", HeaderProjection.None, (request, _) =>
    {
        Interlocked.Increment(ref callbacks);
        return new(new HttpResponse(200, request.Body));
    }),
    Endpoint.Streaming("POST", "/pull", HeaderProjection.None, async (_, body, _) =>
    {
        Interlocked.Increment(ref callbacks);
        await body.DrainAsync();
        return new HttpResponse(200);
    })
]);

static async ValueTask Echo(ServerHandoff channel, CancellationToken token)
{
    byte[] data = new byte[1];
    if (await channel.ReadAsync(data) != 1) throw new EndOfStreamException();
    await channel.WriteAsync(data);
    await channel.FlushAsync();
}

using var stop = new CancellationTokenSource();
using var http = new TcpListener(IPAddress.Loopback, 0);
using var handoff = new TcpListener(IPAddress.Loopback, 0);
http.Start();
handoff.Start();
var ordinary = plan.ListenAsync(http.Server, stop.Token);
var switching = HttpServer.ListenAsync(handoff.Server,
    options with { UpgradeProtocol = "chat", TunnelAuthority = "example.org:443" },
    (request, _) => new(request.Method == "CONNECT" ? HttpResponse.AcceptTunnel(Echo)
        : HttpResponse.AcceptUpgrade(Echo)), stop.Token);
Console.WriteLine($"{((IPEndPoint)http.LocalEndpoint).Port} {((IPEndPoint)handoff.LocalEndpoint).Port}");
while (Console.ReadLine() is string line)
{
    switch (line.Split(' '))
    {
        case ["pair", var cpu, var memory]:
            pressure.Publish(uint.Parse(cpu), uint.Parse(memory));
            break;
        case ["advance", var ms]:
            clock.Advance(TimeSpan.FromMilliseconds(int.Parse(ms)));
            break;
        case ["missing"]:
            pressure.Unavailable();
            break;
        case ["stats"]:
            Console.WriteLine($"{budget.Available} {Volatile.Read(ref callbacks)} {metrics[ExchangeOutcome.Overloaded]}");
            continue;
        default:
            throw new InvalidDataException(line);
    }
    Console.WriteLine(line);
}
stop.Cancel();
try { await Task.WhenAll(ordinary, switching); }
catch (OperationCanceledException) when (stop.IsCancellationRequested) { }

// Only pressure ages on this clock. All network deadlines still use real time.
sealed class Clock : TimeProvider
{
    long now;
    public override long TimestampFrequency => TimeSpan.TicksPerSecond;
    public override long GetTimestamp() => Interlocked.Read(ref now);
    internal void Advance(TimeSpan elapsed) => Interlocked.Add(ref now, elapsed.Ticks);
}
