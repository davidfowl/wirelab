using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using Http11;

if (Stopwatch.Frequency != 1_000_000_000 || Environment.ProcessorCount != 2)
    throw new PlatformNotSupportedException("Expected Linux nanosecond clock and two processors");
int queued = int.Parse(args[1]);
if (queued is not (0 or 1 or 128) || args[0] is not ("direct" or "prepare"))
    throw new ArgumentException("Expected direct|prepare and 0|1|128");
using var process = Process.GetCurrentProcess();
var reply = new HttpResponse(200, "ok"u8.ToArray());
var prep = args[0] == "prepare" ? Serve(1) : null;
var target = Serve(queued);
// Include the entire process up to this point, even when nobody connected.
// Keep JSON code generation outside both listener windows.
long allocated = GC.GetTotalAllocatedBytes(precise: true);
process.Refresh();
long rss = process.WorkingSet64;
long peak = process.PeakWorkingSet64;
long cpu = process.TotalProcessorTime.Ticks * 100;
Console.WriteLine(JsonSerializer.Serialize(new { prep, target, cpu, allocated, rss, peak }));

object Serve(int count)
{
    var options = new ServerOptions { MaxConnections = 128 };
    using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(10));
    using var listener = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
    listener.Bind(new IPEndPoint(IPAddress.Loopback, 0));
    listener.Listen(256);
    int calls = 0, heads = 0;
    long? front = null;
    long[] entries = new long[count];

    ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
    {
        long stamp = Stopwatch.GetTimestamp();
        entries[Interlocked.Increment(ref calls) - 1] = stamp;
        if (request.Authority == "head")
        {
            Interlocked.Increment(ref heads);
            front = stamp;
        }
        return new(reply);
    }

    long offer = Stopwatch.GetTimestamp();
    Console.WriteLine(((IPEndPoint)listener.LocalEndPoint!).Port);
    Expect("armed");
    long start = Stopwatch.GetTimestamp();
    var serving = HttpServer.ListenGracefullyAsync(listener, options, Handle, stop.Token);
    long returned = Stopwatch.GetTimestamp();
    Expect("done");
    long done = Stopwatch.GetTimestamp();
    stop.Cancel();
    var result = serving.WaitAsync(TimeSpan.FromSeconds(10)).GetAwaiter().GetResult();
    long joined = Stopwatch.GetTimestamp();
    if (result != ShutdownResult.Drained || calls != count || heads != Math.Min(1, count))
        throw new InvalidDataException("Unexpected drain or request count");
    Console.WriteLine("drained");
    Expect("closed");
    return new { offer, start, returned, front, last = count == 0 ? (long?)null : entries.Max(),
        done, joined, calls };
}

static void Expect(string signal)
{
    if (Console.ReadLine() != signal) throw new InvalidDataException($"Expected {signal}");
}
