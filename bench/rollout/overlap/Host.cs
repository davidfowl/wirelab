using System.Collections.Concurrent;
using System.Diagnostics;
using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using Http11;

if (!OperatingSystem.IsLinux() || Stopwatch.Frequency != 1_000_000_000)
    throw new PlatformNotSupportedException("Expected Linux monotonic nanoseconds");
if (args.Length != 2 || args[1] is not ("o" or "n"))
    throw new ArgumentException("Expected inherited descriptor and o|n");
string generation = args[1];
using var process = Process.GetCurrentProcess();
var options = new ServerOptions { MaxConnections = 128, Backlog = 1024, ShutdownTimeout = TimeSpan.FromSeconds(5) };
var calls = new ConcurrentQueue<Call>();

ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
{
    long at = Stopwatch.GetTimestamp();
    int id = int.Parse(request.Path.AsSpan(1), NumberStyles.None, CultureInfo.InvariantCulture);
    int bytes = request.Body.Length;
    calls.Enqueue(new(id, request.Method, bytes, at));
    if (request.Method == "POST" ? !request.Body.Span.SequenceEqual("abc"u8)
                                 : request.Method != "GET" || bytes != 0)
        throw new InvalidDataException("Unexpected rollout request");
    return new(HttpResponse.Text($"{generation}:{id}:{request.Method}:{bytes}"));
}

// Keep stdin on the main thread. No accept on the shared socket until go,
// even if the replacement runs a private request (spec/ACTIVATION.md).
Console.WriteLine("ready");
string? command = Console.ReadLine();
bool reject = false;
if (command == "warm")
{
    using (var probe = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp))
    {
        probe.Bind(new IPEndPoint(IPAddress.Loopback, 0));
        probe.Listen(options.Backlog);
        Serve(probe, warm: true);
    }
    if (calls.Count != 1 || !calls.TryPeek(out var call) || call is not { id: 0, method: "GET", bytes: 0 })
        throw new InvalidDataException("Expected one private GET /0");
    Console.WriteLine("warm");
    command = Console.ReadLine();
    reject = command == "reject";
}
using (var handle = new SafeSocketHandle(int.Parse(args[0]), ownsHandle: true))
{
    if (!reject)
    {
        if (command != "go") throw new InvalidDataException("Expected go");
        using var listener = new Socket(handle);
        Serve(listener, warm: false);
    }
}
if (reject) Console.WriteLine("rejected");

// Include private preparation in the process totals. Take the samples
// before generating the final JSON report.
long allocated = GC.GetTotalAllocatedBytes(precise: true);
process.Refresh();
long rss = process.WorkingSet64;
long cpu = process.TotalProcessorTime.Ticks * 100;
Console.WriteLine(JsonSerializer.Serialize(new { calls, cpu, allocated, rss }));

void Serve(Socket listener, bool warm)
{
    using var stop = new CancellationTokenSource();
    var serving = HttpServer.ListenGracefullyAsync(listener, options, Handle, stop.Token);
    Console.WriteLine(warm ? ((IPEndPoint)listener.LocalEndPoint!).Port.ToString(CultureInfo.InvariantCulture) : "go");
    string? signal = Console.ReadLine();
    if (warm ? signal != "end" : signal is not ("stop" or "expire"))
        throw new InvalidDataException("Unexpected stop command");
    // Only the negative control withholds the upload through expiry.
    // Keep the actual server timeout unchanged for this schedule.
    bool expire = signal == "expire";
    stop.Cancel();
    // Cancellation has returned. An admitted request can still be running.
    if (!warm) Console.WriteLine("stopping");
    var expected = expire ? ShutdownResult.TimedOut : ShutdownResult.Drained;
    if (serving.GetAwaiter().GetResult() != expected)
        throw new InvalidDataException($"Expected {expected}");
    if (!warm) Console.WriteLine(expire ? "expired" : "drained");
}

readonly record struct Call(int id, string method, int bytes, long at);
