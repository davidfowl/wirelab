using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using Http11;

if (args is ["eager", "32", "retention", var waveRounds, "natural" or "forced" or "external"])
{
    Saturation.Run(false, int.Parse(waveRounds), args[4]);
    return;
}

if (args is ["eager" or "demand", "32", "saturation", var rounds])
{
    Saturation.Run(args[0] == "demand", int.Parse(rounds));
    return;
}

if (args.Length != 2 || args[0] is not ("eager" or "demand") || args[1] is not ("2" or "32")
    || Thread.CurrentThread.IsThreadPoolThread || Stopwatch.Frequency != 1_000_000_000)
    throw new ArgumentException("Expected eager|demand 2|32 and nanosecond clock");

int capacity = int.Parse(args[1]);
bool demand = args[0] == "demand";
using var process = Process.GetCurrentProcess();
var watchdog = TimeSpan.FromSeconds(15);
using var entered = new CountdownEvent(2);
using var gate = new ManualResetEventSlim();
using var listener = new TcpListener(IPAddress.Loopback, 0);
using var stop = new CancellationTokenSource();
var metrics = new ServerMetrics();
int errors = 0, active = 0, owners = 0;
var options = new ServerOptions { Metrics = metrics, ConnectionError = _ => Interlocked.Increment(ref errors) };
var ok = HttpResponse.Text("ok");
var done = HttpResponse.Text("done");
long stamp = Stopwatch.GetTimestamp();
using var workers = new BlockingWorkers(capacity, startOnDemand: demand);
long setup = Stopwatch.GetTimestamp() - stamp;
listener.Start();
var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token);
Console.WriteLine($"{((IPEndPoint)listener.LocalEndpoint).Port} {setup}");

try
{
    Command("begin");
    Snapshot();
    int peak = 0;
    foreach (var (count, ms) in new[] { (0, 2000), (1, 500), (2, 500), (2, 500), (0, 6000) })
    {
        peak = Math.Max(count, peak);
        gate.Reset();
        entered.Reset();
        owners = 0;
        Volatile.Write(ref active, count);
        Command("run");
        long allocated = GC.GetTotalAllocatedBytes(true);
        var cpu = process.TotalProcessorTime;
        Console.WriteLine("run");
        Command("arm");
        if (!entered.Wait(watchdog)) throw new TimeoutException("Missing owner");
        Console.WriteLine($"ready {Stopwatch.GetTimestamp()}");
        long start = long.Parse(Console.ReadLine() ?? throw new EndOfStreamException());
        long deadline = checked(start + ms * 1_000_000L);
        while (Stopwatch.GetTimestamp() < deadline) Thread.Sleep(1);
        long release = Stopwatch.GetTimestamp();
        gate.Set();
        Console.WriteLine($"released {release}");
        Command("next");
        long bytes = GC.GetTotalAllocatedBytes(true) - allocated;
        process.Refresh();
        long ticks = (process.TotalProcessorTime - cpu).Ticks;
        if (owners != 2 || workers.Started != (demand ? peak : capacity))
            throw new InvalidOperationException("Unexpected worker count");
        Console.WriteLine("next");
        Console.WriteLine($"cost {ticks * 100} {bytes}");
        Snapshot();
    }
    Command("stop");
}
finally
{
    gate.Set();
    stop.Cancel();
    if (serving.WaitAsync(watchdog).GetAwaiter().GetResult() != ShutdownResult.Drained || errors != 0)
        throw new InvalidOperationException("Listener failed to drain");
}

foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
    if (metrics[outcome] != (outcome == ExchangeOutcome.Completed ? 18 + 5 * 258 : 0))
        throw new InvalidOperationException($"Unexpected {outcome} count");
Console.WriteLine("done");

static void Command(string word)
{
    if (Console.ReadLine() != word) throw new InvalidDataException($"Expected {word}");
}

void Snapshot()
{
    process.Refresh();
    Console.WriteLine($"sample {workers.Started} {process.WorkingSet64} {process.Threads.Count}");
}

void Hold(CancellationToken token)
{
    if (Thread.CurrentThread.IsThreadPoolThread) throw new InvalidOperationException("Wrong wait site");
    entered.Signal();
    if (!gate.Wait(watchdog, token)) throw new TimeoutException("Missing release");
}

async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
{
    if (request.Method != "GET") throw new InvalidDataException("Expected GET");
    if (request.Path == "/ping") return ok;
    if (request.Path != "/hold") throw new InvalidDataException("Unexpected path");
    if (Interlocked.Increment(ref owners) <= Volatile.Read(ref active))
        await (workers.TryRun(Hold, token) ?? throw new InvalidOperationException("Lost capacity"));
    else
        entered.Signal();
    return done;
}
