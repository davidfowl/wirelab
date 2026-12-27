using System.Net;
using System.Net.Sockets;
using Http11;

bool startOnDemand = args switch
{
    [] => false,
    ["--on-demand"] => true,
    _ => throw new ArgumentException("Pass --on-demand or no arguments")
};

using var entered = new SemaphoreSlim(0);
using var released = new ManualResetEventSlim();
using var workers = new BlockingWorkers(2, startOnDemand);

// Stand in for a synchronous dependency. Only dedicated workers wait here.
void Work(CancellationToken token)
{
    entered.Release();
    released.Wait(token);
}

async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
{
    switch (request.Method, request.Path)
    {
        case ("GET", "/work"):
            var job = workers.TryRun(Work, token);
            if (job is null) return HttpResponse.Text("busy", 503);
            await job;
            return HttpResponse.Text("done");
        case ("GET", "/health"):
            return HttpResponse.Text("ok");
        case ("POST", "/release"):
            released.Set();
            return new HttpResponse(204);
        default:
            return new HttpResponse(404);
    }
}

using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var address = (IPEndPoint)listener.LocalEndpoint;
using var stop = new CancellationTokenSource();
var serving = HttpServer.ListenGracefullyAsync(listener.Server, new ServerOptions(), Handle, stop.Token);
var timeout = TimeSpan.FromSeconds(15);
using var check = new CancellationTokenSource(timeout);

try
{
    await RunBatch();
    // A single follow-up could miss a lost slot. Require both workers again.
    released.Reset();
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
    var pending = Task.WhenAll(GetWork(), GetWork());
    try
    {
        // Wait for both operations to enter the dependency before testing capacity.
        await entered.WaitAsync(check.Token);
        await entered.WaitAsync(check.Token);
        await Expect("GET", "/work", 503, "busy"u8.ToArray());
        await Expect("GET", "/health", 200, "ok"u8.ToArray());
        await Expect("POST", "/release", 204);
        if (!released.IsSet) throw new InvalidOperationException("Release did not reach the workers");
    }
    finally
    {
        released.Set();
        await pending;
    }

    Task GetWork() => Expect("GET", "/work", 200, done);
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
