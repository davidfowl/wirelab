using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using Http11;

if (args.Length != 1 || args[0] is not ("plain" or "sync" or "async" or "dedicated"))
    throw new ArgumentException("Expected plain, sync, async or dedicated");
if (Thread.CurrentThread.IsThreadPoolThread || Stopwatch.Frequency != 1_000_000_000)
    throw new InvalidOperationException("Need an independent driver and nanosecond clock");

string mode = args[0];
const int holds = 2, peers = 18, pings = 256;
int[] windows = [500, 500, 500, 500, 2000];
var watchdog = TimeSpan.FromSeconds(10);
using var entered = new CountdownEvent(holds);
using var release = new SemaphoreSlim(0, holds);
using var workers = mode == "dedicated" ? new BlockingWorkers(holds) : null;
int[] sites = new int[holds];
int calls = 0, errors = 0;
var ok = HttpResponse.Text("ok");
var done = HttpResponse.Text("done");
var metrics = new ServerMetrics();
var options = new ServerOptions { Metrics = metrics, ConnectionError = _ => Interlocked.Increment(ref errors) };
using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
using var stop = new CancellationTokenSource();
var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token);
Console.WriteLine(((IPEndPoint)listener.LocalEndpoint).Port);

try
{
    Command("begin");
    using var process = Process.GetCurrentProcess();
    long startRss = process.WorkingSet64;
    var startCpu = process.TotalProcessorTime;
    long startBytes = GC.GetTotalAllocatedBytes(true);
    Console.WriteLine("begin");

    foreach (int window in windows)
    {
        Command("arm");
        if (!entered.Wait(watchdog)) throw new TimeoutException("Missing hold");
        if ((mode is "sync" or "dedicated") && sites[0] == sites[1])
            throw new InvalidOperationException("Expected distinct blocking threads");
        Console.WriteLine($"ready {Stopwatch.GetTimestamp()}");

        // Keep release independent of both the pool and the HTTP probes.
        long start = long.Parse(Console.ReadLine() ?? throw new EndOfStreamException());
        long deadline = checked(start + window * 1_000_000L);
        while (Stopwatch.GetTimestamp() < deadline) Thread.Sleep(1);
        long released = Stopwatch.GetTimestamp();
        if (mode != "plain") release.Release(holds);
        Console.WriteLine($"released {released}");

        // The client has now verified every response from this batch.
        Command("next");
        if (calls != holds || release.CurrentCount != 0)
            throw new InvalidOperationException("Hold count or release mismatch");
        calls = 0;
        entered.Reset();
        Console.WriteLine("next");
    }

    long allocated = GC.GetTotalAllocatedBytes(true) - startBytes;
    process.Refresh();
    long cpu = (process.TotalProcessorTime - startCpu).Ticks * 100;
    Console.WriteLine($"stats {cpu} {allocated} {startRss} {process.WorkingSet64} {process.PeakWorkingSet64} {ThreadPool.ThreadCount}");
    Command("stop");
}
catch
{
    // A failed control exchange must not strand either blocking worker.
    int spare = holds - release.CurrentCount;
    if (mode != "plain" && spare > 0) release.Release(spare);
    throw;
}
finally
{
    stop.Cancel();
    if (serving.WaitAsync(watchdog).GetAwaiter().GetResult() != ShutdownResult.Drained || errors != 0)
        throw new InvalidOperationException("Listener failed to drain cleanly");
}

int expected = peers + windows.Length * (holds + pings);
foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
    if (metrics[outcome] != (outcome == ExchangeOutcome.Completed ? expected : 0))
        throw new InvalidOperationException($"Unexpected {outcome} count {metrics[outcome]}");
Console.WriteLine("done");

static void Command(string command)
{
    if (Console.ReadLine() != command) throw new InvalidDataException($"Expected {command}");
}

void Enter(bool pool)
{
    if (Thread.CurrentThread.IsThreadPoolThread != pool)
        throw new InvalidOperationException("Wrong wait site");
    int index = Interlocked.Increment(ref calls) - 1;
    sites[index] = Environment.CurrentManagedThreadId;
    entered.Signal();
}

void Block(CancellationToken token)
{
    Enter(false);
    release.Wait(token);
}

async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
{
    if (request.Method != "GET") throw new InvalidDataException("Expected GET");
    if (request.Path == "/ping") return ok;
    if (request.Path != "/hold") throw new InvalidDataException("Unexpected path");
    if (workers != null)
    {
        var job = workers.TryRun(Block, token);
        if (job == null) return new HttpResponse(503);
        await job;
    }
    else
    {
        Enter(true);
        if (mode == "sync") release.Wait(token);
        if (mode == "async") await release.WaitAsync(token);
    }
    return done;
}
