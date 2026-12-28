// A host for the C# library that records the marks of vigil/models/shutdown.vigil.
// Public API only. Same protocol as ../host.c: GET /work/ID/MS, a line on standard
// input stops the listener, marks go to standard output on the monotonic clock.
using System.Diagnostics;
using Http11;

// GRACE_MS PORT [ignore-cancel]. The library opens the listener, so that it is the library's to close.
int grace = int.Parse(args[0]);
int port = int.Parse(args[1]);
bool ignoreCancel = args.Length > 2 && args[2] == "ignore-cancel";
var gate = new object();

// On Linux, Stopwatch reads CLOCK_MONOTONIC in nanoseconds, the clock the driver uses.
if (Stopwatch.Frequency != 1_000_000_000) throw new PlatformNotSupportedException("Expected a nanosecond monotonic clock");

void Mark(string name, int? id = null)
{
    long at = Stopwatch.GetTimestamp();
    lock (gate) Console.Out.WriteLine(id is int n ? $"{name}({n}) {at}" : $"{name} {at}");
}

async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken cancellation)
{
    string[] parts = request.Path.Split('/');
    if (parts.Length != 4 || parts[1] != "work" || !int.TryParse(parts[2], out int id) || !int.TryParse(parts[3], out int ms))
        return new HttpResponse(404, "Not found"u8.ToArray());
    Mark("started", id);
    // The control blocks its thread. An awaited delay that ignored the token
    // would not hold the listener: it is abandoned when grace expires.
    if (ignoreCancel) Thread.Sleep(ms);
    try
    {
        if (!ignoreCancel) await Task.Delay(ms, cancellation);
    }
    catch (OperationCanceledException)
    {
        Mark("cut", id);
        return new HttpResponse(503, "stopping"u8.ToArray());
    }
    return new HttpResponse(200, "done"u8.ToArray());
}

var options = new ServerOptions { Port = port, ShutdownTimeout = TimeSpan.FromMilliseconds(grace) };
using var stop = new CancellationTokenSource();
var serving = HttpServer.ListenGracefullyAsync(options, Handle, stop.Token);
if (serving.IsCompleted) await serving;
Console.Out.WriteLine($"port {port}");
Console.Out.Flush();
if (Console.ReadLine() is not null)
{
    Mark("stop_began");
    stop.Cancel();
}
var result = await serving;
Mark("stopped");
Console.Out.WriteLine($"result {result}");
