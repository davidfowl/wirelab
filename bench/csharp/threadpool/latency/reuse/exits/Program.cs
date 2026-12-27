using System.Net;
using System.Net.Sockets;
using Http11;

if (args is not ["cancel" or "close", "async" or "sync"])
    throw new ArgumentException("Expected cancel|close async|sync");

var payload = new byte[8 * 1024 * 1024];
for (int i = 0; i < payload.Length; i++) payload[i] = (byte)i;
var resumed = 0;
using var release = new SemaphoreSlim(0, 1);
using var write = new CancellationTokenSource();
using var stop = new CancellationTokenSource();
using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var metrics = new ServerMetrics();
var options = new ServerOptions { MaxRequests = 2, Metrics = metrics };
var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token);
Console.WriteLine(((IPEndPoint)listener.LocalEndpoint).Port);

// Never run a synchronous cancellation callback on the control reader.
// It could be waiting for the very release this reader has to deliver.
Task cancelled = Task.CompletedTask;
if (args[0] == "cancel")
{
    Command("cancel");
    cancelled = write.CancelAsync();
}
// A second schedule requests graceful stop while the exception
// handler is still suspended. Its outcome must not settle at stop.
string? command = Console.ReadLine();
bool draining = command == "drain";
if (draining)
{
    stop.Cancel();
    await Task.Delay(TimeSpan.FromMilliseconds(100));
    if (serving.IsCompleted) throw new InvalidOperationException("Stopped before producer left");
    foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
        if (metrics[outcome] != (outcome == ExchangeOutcome.Completed ? 1 : 0))
            throw new InvalidOperationException("Settled before producer left");
    Console.WriteLine("draining");
    Command("release");
}
else if (command != "release") throw new InvalidDataException("Expected release");
release.Release();
await cancelled;
if (!draining)
{
    Command("stop");
    stop.Cancel();
}
if (await serving != ShutdownResult.Drained) throw new InvalidOperationException("Drain failed");
var failed = args[0] == "cancel" ? ExchangeOutcome.ApplicationFailed : ExchangeOutcome.TransportFailed;
foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
    if (outcome != ExchangeOutcome.Completed && metrics[outcome] != (outcome == failed ? 1 : 0))
        throw new InvalidOperationException($"Unexpected {outcome} count {metrics[outcome]}");
Console.WriteLine($"drained {metrics[ExchangeOutcome.Completed]} {failed}");

static void Command(string expected)
{
    if (Console.ReadLine() != expected) throw new InvalidDataException($"Expected {expected}");
}

ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token) =>
    ValueTask.FromResult(request.Path switch
    {
        "/probe" => HttpResponse.Text("ok"),
        "/pressure" => HttpResponse.Stream(Produce, payload.Length),
        _ => throw new InvalidDataException("Unexpected path")
    });

ValueTask Produce(HttpResponseBody body, CancellationToken token)
{
    var sending = args[0] == "cancel" ? body.WriteAsync(payload, write.Token) : body.WriteAsync(payload);
    if (sending.IsCompleted) throw new InvalidOperationException("Expected pending transport");
    var pending = Observe(sending, token);
    if (pending.IsCompleted || Volatile.Read(ref resumed) != 0)
        throw new InvalidOperationException("Expected suspended producer");
    Console.WriteLine("suspended");
    return pending;
}

async ValueTask Observe(ValueTask sending, CancellationToken token)
{
    try { await sending; }
    catch (Exception error)
    {
        bool pool = Thread.CurrentThread.IsThreadPoolThread;
        Volatile.Write(ref resumed, 1);
        if (token.IsCancellationRequested ||
            !(args[0] == "cancel" && error is OperationCanceledException && write.IsCancellationRequested ||
              args[0] == "close" && error is IOException))
            throw;
        Console.WriteLine($"resumed {pool} {error.GetType().Name}");
        if (args[1] == "async") await release.WaitAsync(token);
        else release.Wait(token);
        throw;
    }
    throw new InvalidOperationException("Unexpected successful write");
}
