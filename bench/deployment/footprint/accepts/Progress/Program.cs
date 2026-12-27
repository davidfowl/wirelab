// #296. A permit for AcceptAsync must not stay with an accepted connection.
// Run on a disposable library with -p:Library=/path/to/Http11.csproj.
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

const int peers = 16;
int slots = args switch
{
    [] => peers,
    ["--slots", var count] when int.Parse(count) is >= 1 and <= peers => int.Parse(count),
    _ => throw new ArgumentException("Expected --slots 1..16")
};
var watchdog = TimeSpan.FromSeconds(10);
using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var options = new ServerOptions { MaxConnections = slots, Metrics = new ServerMetrics() };
using var stop = new CancellationTokenSource();
var first = new Gate(peers);
var refill = new Gate(peers);
var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, async (request, token) =>
{
    if (request.Path.StartsWith("/first/", StringComparison.Ordinal)) await first.Enter(token);
    if (request.Path.StartsWith("/refill/", StringComparison.Ordinal)) await refill.Enter(token);
    return HttpResponse.Text("old" + request.Path);
}, stop.Token);

Task Wave(string name) => Task.WhenAll(Enumerable.Range(0, peers).Select(async id =>
{
    using var peer = new TcpClient();
    await peer.ConnectAsync((IPEndPoint)listener.LocalEndpoint);
    using var reader = new StreamReader(peer.GetStream(), Encoding.ASCII);
    await Send(peer, $"/{name}/{id}", close: name == "refill");
    await Reply(reader, $"old/{name}/{id}", close: name == "refill");
    if (name == "first")
    {
        await Send(peer, $"/reuse/{id}", close: true);
        await Reply(reader, $"old/reuse/{id}", close: true);
    }
}));

// Hold every handler, then verify a second request on each original socket.
var clients = Wave("first");
await first.Full("first", watchdog);
first.Release();
await clients.WaitAsync(watchdog);

// Fill the freed slots and queue one more client before stopping. Its exact
// TCP connection must reach the next generation (spec/ACTIVATION.md).
clients = Wave("refill");
await refill.Full("refill", watchdog);
using var queued = new TcpClient();
await queued.ConnectAsync((IPEndPoint)listener.LocalEndpoint).WaitAsync(watchdog);
await Send(queued, "/queued", close: true);
if (!listener.Pending()) throw new InvalidDataException("Expected queued peer");
stop.Cancel();
refill.Release();
await clients.WaitAsync(watchdog);
if (await serving.WaitAsync(watchdog) != ShutdownResult.Drained || !listener.Pending())
    throw new InvalidDataException("Old server did not drain with the backlog intact");

// Leave spare slots waiting for accepts and stop with the listener borrowed.
using var nextStop = new CancellationTokenSource();
var next = HttpServer.ListenGracefullyAsync(listener.Server, options,
    (request, _) => ValueTask.FromResult(HttpResponse.Text("new" + request.Path)), nextStop.Token);
using var queuedReader = new StreamReader(queued.GetStream(), Encoding.ASCII);
await Reply(queuedReader, "new/queued", close: true).WaitAsync(watchdog);
queued.Close();
nextStop.Cancel();
if (await next.WaitAsync(watchdog) != ShutdownResult.Drained || listener.Pending())
    throw new InvalidDataException("Replacement did not drain");
foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
    if (options.Metrics[outcome] != (outcome == ExchangeOutcome.Completed ? 3 * peers + 1 : 0))
        throw new InvalidDataException($"Unexpected {outcome} count {options.Metrics[outcome]}");
Console.WriteLine($"{peers} concurrent handlers, reuse, refill, queued handover and spare-slot stop passed");

static ValueTask Send(TcpClient peer, string path, bool close) =>
    peer.GetStream().WriteAsync(Encoding.ASCII.GetBytes($"GET {path} HTTP/1.1\r\nHost: a\r\n" +
        (close ? "Connection: close\r\n" : "") + "\r\n"));

static async Task Reply(StreamReader reader, string body, bool close)
{
    if (await reader.ReadLineAsync() != "HTTP/1.1 200 OK") throw new InvalidDataException("Wrong status");
    int lengths = 0;
    bool closing = false;
    while ((await reader.ReadLineAsync() ?? throw new EndOfStreamException()) is { Length: > 0 } line)
    {
        if (line == $"Content-Length: {body.Length}") lengths++;
        if (line == "Connection: close") closing = true;
    }
    var data = new char[body.Length];
    if (lengths != 1 || closing != close || await reader.ReadBlockAsync(data) != data.Length ||
        new string(data) != body || (close && await reader.ReadAsync(new char[1]) != 0))
        throw new InvalidDataException($"Wrong response for {body}");
}

sealed class Gate(int expected)
{
    readonly TaskCompletionSource full = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly TaskCompletionSource release = new(TaskCreationOptions.RunContinuationsAsynchronously);
    int entered;

    public Task Enter(CancellationToken token)
    {
        if (Interlocked.Increment(ref entered) == expected) full.SetResult();
        return release.Task.WaitAsync(token);
    }

    public async Task Full(string phase, TimeSpan timeout)
    {
        try { await full.Task.WaitAsync(timeout); }
        catch (TimeoutException) { throw new TimeoutException($"{phase} held {entered}/{expected} handlers"); }
    }

    public void Release() => release.SetResult();
}
