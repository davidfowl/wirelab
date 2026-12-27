using System.Net;
using System.Net.Sockets;
using Http11;

bool startOnDemand = false;
int? requested = null;
for (int i = 0; i < args.Length; i++)
{
    if (args[i] == "--on-demand" && !startOnDemand)
        startOnDemand = true;
    else if (args[i] == "--workers" && requested is null && ++i < args.Length
             && int.TryParse(args[i], out int count) && count is >= 1 and <= 32)
        requested = count;
    else
        throw new ArgumentException("Expected [--workers 1..32] [--on-demand]");
}

int capacity = requested ?? 2;
using var app = new BlockingApplication(capacity, startOnDemand);
using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var address = (IPEndPoint)listener.LocalEndpoint;
using var stop = new CancellationTokenSource();
var serving = HttpServer.ListenGracefullyAsync(listener.Server, new ServerOptions(), app.Handle, stop.Token);
var timeout = TimeSpan.FromSeconds(15);
using var check = new CancellationTokenSource(timeout);

try
{
    await RunBatch();
    // A single follow-up could miss a lost slot. Require every worker again.
    app.Reset();
    await RunBatch();
}
finally
{
    stop.Cancel();
    if (await serving.WaitAsync(timeout) != ShutdownResult.Drained)
        throw new InvalidOperationException("Listener failed to drain");
}
Console.WriteLine("Both batches completed at full capacity and the listener drained.");

async Task RunBatch()
{
    var done = "done"u8.ToArray();
    var pending = Task.WhenAll(Enumerable.Range(0, capacity).Select(_ => Expect("GET", "/work", 200, done)));
    try
    {
        await app.WaitUntilFullAsync(check.Token);
        await Expect("GET", "/work", 503, "busy"u8.ToArray());
        await Expect("GET", "/health", 200, "ok"u8.ToArray());
        await Expect("POST", "/release", 204);
        if (!app.Released) throw new InvalidOperationException("Release did not reach the workers");
    }
    finally
    {
        app.Release();
        await pending;
    }
}

async Task Expect(string method, string path, int status, ReadOnlyMemory<byte> body = default)
{
    using var socket = new TcpClient();
    await socket.ConnectAsync(address, check.Token);
    await using var client = new ClientConnection(socket.GetStream(), address.ToString());
    var response = await client.SendAsync(new ClientRequest(method, path) { Close = true }, check.Token);
    if (response.StatusCode != status || !response.Body.Span.SequenceEqual(body.Span))
        throw new InvalidDataException($"Unexpected reply to {method} {path} (status {response.StatusCode})");
    Console.WriteLine($"{method} {path} returned {status}");
}
