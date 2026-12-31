using System.Net.Sockets;
using Http11;

// The two-writer profile of tests/library/outcomes.py. The fourth number
// after the switch is the delay for a different fixture's late callback.
if (args is not ["--outcomes", var port, "2", var grace, _, var head, var body, var write, var handoff, var memory])
    throw new ArgumentException("Expected the two-worker producer profile");

static TimeSpan Milliseconds(string value) => TimeSpan.FromMilliseconds(int.Parse(value));
var metrics = new ServerMetrics();
var options = new ServerOptions
{
    Port = int.Parse(port), MaxConnections = 2, Metrics = metrics,
    ShutdownTimeout = Milliseconds(grace), HeaderTimeout = Milliseconds(head),
    BodyTimeout = Milliseconds(body), WriteTimeout = Milliseconds(write),
    HandoffTimeout = Milliseconds(handoff), MaxBodyBytes = 4, MaxBufferedBodyBytes = long.Parse(memory)
};
var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
var producers = new Task[options.MaxConnections];
var block = new byte[64 * 1024];
Array.Fill(block, (byte)'x');
var outcomes = Enum.GetValues<ExchangeOutcome>();
var reported = new long[outcomes.Length];
using var stop = new CancellationTokenSource();
var listener = HttpServer.ListenGracefullyAsync(options, Handle, stop.Token);
if (listener.IsCompleted)
{
    try { await listener; }
    catch (SocketException error) when (error.SocketErrorCode == SocketError.AddressAlreadyInUse)
    {
        Console.WriteLine("unbound");
        return;
    }
    throw new InvalidDataException("Listener stopped before startup");
}

Console.WriteLine("ready");
var observer = Observe();
var command = Console.ReadLine();
if (command == "release")
{
    release.SetResult();
    command = Console.ReadLine();
}
if (command != "stop") throw new InvalidDataException("Expected stop");
stop.Cancel();
var result = await listener;
// The listener joins socket I/O. Each application continuation can still
// be about to report its retries. Check both tasks even on grace expiry.
await Task.WhenAll(producers);
await observer;
if (metrics[ExchangeOutcome.HandlerTimeout] != 0)
    throw new InvalidDataException("Unexpected handler timeout");
if (result == ShutdownResult.TimedOut && metrics[ExchangeOutcome.Cancelled] != producers.Length)
    throw new InvalidDataException("Expected both blocked exchanges to be cancelled");
var ended = result == ShutdownResult.Drained ? ListenerOutcome.Drained : ListenerOutcome.TimedOut;
foreach (var outcome in Enum.GetValues<ListenerOutcome>())
    if (metrics.ListenerCount(outcome) != (outcome == ended ? 1 : 0))
        throw new InvalidDataException("Listener outcome disagrees with stop");
Console.WriteLine($"stopped {result}");
foreach (var outcome in outcomes)
    if (outcome != ExchangeOutcome.HandlerTimeout)
        Console.WriteLine($"total {outcome} {metrics[outcome]}");

async Task Observe()
{
    // Match the sampling interval in ListenerOutcomes. Publish each
    // counter change independently of the producers' own observations.
    using var timer = new PeriodicTimer(TimeSpan.FromMilliseconds(5));
    do
    {
        bool stopped = listener.IsCompleted;
        foreach (var outcome in outcomes)
        {
            long count = metrics[outcome];
            while (reported[(int)outcome] < count)
            {
                Console.WriteLine(outcome);
                reported[(int)outcome]++;
            }
        }
        if (stopped) return;
    } while (await timer.WaitForNextTickAsync());
}

async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
{
    if (request.Path == "/hold")
    {
        Console.WriteLine("entered");
        await release.Task.WaitAsync(token);
        return HttpResponse.Text("ok");
    }
    int id = request.Path switch
    {
        "/stream/pressure/1" => 1,
        "/stream/pressure/2" => 2,
        _ => throw new InvalidDataException("Unexpected route")
    };
    return HttpResponse.Stream((writer, _) =>
    {
        var task = Produce(writer, id);
        producers[id - 1] = task;
        return new ValueTask(task);
    });
}

async Task Produce(HttpResponseBody writer, int id)
{
    try
    {
        while (true) await writer.WriteAsync(block);
    }
    catch (Exception error) when (error is OperationCanceledException or IOException or SocketException)
    {
        Console.WriteLine($"failed {id}");
    }

    // RFC 9112 §§7.1 and 8, #392. A failed chunk is incomplete. Catch
    // both refusals and return normally so the original outcome must win.
    await RequireRefusal(writer, ReadOnlyMemory<byte>.Empty);
    await RequireRefusal(writer, block.AsMemory(0, 1));
    Console.WriteLine($"refused {id}");
}

static async ValueTask RequireRefusal(HttpResponseBody writer, ReadOnlyMemory<byte> data)
{
    try { await writer.WriteAsync(data); }
    // A detached writer throws ObjectDisposedException, a subclass of
    // InvalidOperationException. Neither case allows more transport I/O.
    catch (InvalidOperationException) { return; }
    throw new InvalidDataException("The writer accepted a retry after failure");
}
