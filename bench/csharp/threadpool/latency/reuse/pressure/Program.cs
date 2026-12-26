using System.Net;
using System.Net.Sockets;
using Http11;

if (args is not ["async" or "sync"]) throw new ArgumentException("Expected async or sync");
var payload = new byte[8 * 1024 * 1024];
for (int i = 0; i < payload.Length; i++) payload[i] = (byte)i;
var resumed = 0;
using var release = new SemaphoreSlim(0, 1);
using var stop = new CancellationTokenSource();
using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var options = new ServerOptions { MaxRequests = 2 };
var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token);
Console.WriteLine(((IPEndPoint)listener.LocalEndpoint).Port);
if (Console.ReadLine() != "release") throw new InvalidDataException("Expected release");
release.Release();
if (Console.ReadLine() != "stop") throw new InvalidDataException("Expected stop");
stop.Cancel();
if (await serving != ShutdownResult.Drained) throw new InvalidOperationException("Drain failed");

ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token) =>
    ValueTask.FromResult(request.Path switch
    {
        "/probe" => HttpResponse.Text("ok"),
        "/pressure" => HttpResponse.Stream(Produce, payload.Length + 4),
        _ => throw new InvalidDataException("Unexpected path")
    });

ValueTask Produce(HttpResponseBody body, CancellationToken token)
{
    var write = body.WriteAsync(payload);
    if (write.IsCompleted) throw new InvalidOperationException("Write did not suspend");

    // A pending write at the call site alone would leave a race with await.
    // Require the async method to return before it reaches the pause.
    var pending = Resume(write, body, token);
    if (pending.IsCompleted || Volatile.Read(ref resumed) != 0)
        throw new InvalidOperationException("Resumed before observation");
    Console.WriteLine("suspended");
    return pending;
}

async ValueTask Resume(ValueTask write, HttpResponseBody body, CancellationToken token)
{
    await write;
    bool pool = Thread.CurrentThread.IsThreadPoolThread;
    int thread = Environment.CurrentManagedThreadId;
    Volatile.Write(ref resumed, 1);
    Console.WriteLine($"resumed {thread} {pool}");
    if (args[0] == "async") await release.WaitAsync(token);
    else release.Wait(token);
    await body.WriteAsync("done"u8.ToArray());
}
