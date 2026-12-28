using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Threading.Tasks.Sources;
using Http11;

// Use the real dispatch path on a loopback listener. The Vigil
// schedules wait until the next operation parks. The TLA+ replay
// deliberately sends the next request before the retry can park.
const BindingFlags Fields = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
var watch = typeof(HttpServer).Assembly.GetType("SocketWatch", true)!
    .GetProperty("Shared", BindingFlags.NonPublic | BindingFlags.Static)!.GetValue(null)
    ?? throw new PlatformNotSupportedException("Linux watch required");
using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(5));
var guard = deadline.Token;
using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
using var stop = new CancellationTokenSource();
int calls = 0;
var serving = HttpServer.ListenGracefullyAsync(listener.Server, new ServerOptions { MaxConnections = 2 },
    (HttpRequest request, CancellationToken _) =>
    {
        if (request.Method != "GET" || request.Target != "/") throw new InvalidDataException();
        Interlocked.Increment(ref calls);
        return ValueTask.FromResult(new HttpResponse(200, "abc"u8.ToArray()));
    }, stop.Token);
using var client = new TcpClient();
await client.ConnectAsync((IPEndPoint)listener.LocalEndpoint, guard);
var stream = client.GetStream();
using var input = new StreamReader(stream, Encoding.ASCII, false, 512, leaveOpen: true);
await Get();
var reader = Reader();
var side = reader.GetType().BaseType!;
var start = Stopwatch.GetTimestamp();
var first = await Waiting(null);
bool race = args is ["race"] or ["clearLate"];
var request = "GET / HTTP/1.1\r\nHost: a\r\n\r\n"u8.ToArray();
var queued = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
int hooks = 0;
if (race)
{
    // In the two instrumented builds only, pause between WouldBlock
    // and rearming. The watch itself (not this driver) reports the GET.
    AppContext.SetData("Retry.OnMiss", (Action)(() =>
    {
        if (Interlocked.Increment(ref hooks) != 1) throw new InvalidDataException("repeated miss");
        stream.Write(request);
        var socket = Field<Socket>(Field<object>(reader, "Stream", side), "Socket");
        while (true)
        {
            guard.ThrowIfCancellationRequested();
            lock (Field<Lock>(watch, "gate"))
            {
                if (Field<int>(reader, "state", side) == 1 && socket.Available == request.Length) break;
            }
            Thread.Sleep(1);
        }
        Mark("queued", request.Length);
        queued.SetResult();
    }));
}
Mark("parked", first.Bytes);
if (first.Bytes != 0) throw new InvalidDataException("already waiting with a destination");

// Exactly the Report -> Execute sequence used by SocketWatch.Watch.
// Only the thread winning Report is permitted to dispatch the side.
if (side.GetMethod("Report", Fields)!.Invoke(reader, null) is not true)
    throw new InvalidDataException("not waiting");
Mark("report", 1);
((IThreadPoolWorkItem)reader).Execute();
if (race)
{
    await queued.Task.WaitAsync(guard);
    if (args is ["clearLate"])
    {
        // The altered reader went back to sleep despite the queued GET.
        // Require this precise observation. A timeout is never a pass.
        var lost = await Waiting(first.Version, request.Length);
        if (lost.Bytes != 0) throw new InvalidDataException("expected an empty wait");
        Mark("stranded", request.Length);
        if (side.GetMethod("Report", Fields)!.Invoke(reader, null) is not true)
            throw new InvalidDataException("expected a sleeping reader");
        Mark("rescue", 1);
        ((IThreadPoolWorkItem)reader).Execute();
    }
    await Reply();
    if (hooks != 1) throw new InvalidDataException("hook count");
    Mark("outcome", 200);
    Mark("answered", 1);
}
else
{
    var second = await Waiting(first.Version);
    Mark("pending", second.Bytes);
}
if (args is ["reuse"])
{
    await Get();
    Mark("outcome", 200);
}
else if (args is ["eof"])
{
    client.Client.Shutdown(SocketShutdown.Send);
    if (await input.ReadAsync(new char[1], guard) != 0) throw new InvalidDataException("extra response");
    Mark("outcome", 0);
}
else if (!race && args is not ["stop"]) throw new ArgumentException();
await stop.CancelAsync();
if (await serving.WaitAsync(guard) != ShutdownResult.Drained ||
    calls != (race || args[0] == "reuse" ? 2 : 1)) throw new InvalidDataException("drain or dispatch count");
if (args[0] == "stop") Mark("outcome", 1);

void Mark(string kind, int value) =>
    Console.WriteLine($"  {kind}({value}) {Stopwatch.GetElapsedTime(start).Ticks * 100}");

static T Field<T>(object value, string name, Type? type = null) =>
    (T)(type ?? value.GetType()).GetField(name, Fields)!.GetValue(value)!;

object Reader()
{
    lock (Field<Lock>(watch, "gate"))
    {
        var streams = Field<Array>(watch, "table").Cast<object>()
            .Select(entry => Field<object?>(entry, "Item1")).OfType<object>();
        return Field<object>(streams.Single(), "Reader");
    }
}

async Task<(short Version, int Bytes)> Waiting(short? prior, int expected = 0)
{
    var socket = Field<Socket>(Field<object>(reader, "Stream", side), "Socket");
    short Version() => Field<ManualResetValueTaskSourceCore<int>>(reader, "Result", side).Version;
    while (true)
    {
        guard.ThrowIfCancellationRequested();
        if (Field<int>(reader, "state", side) == 2 && Version() != prior)
        {
            short version = Version();
            var memory = Field<Memory<byte>>(reader, "destination");
            if (memory.IsEmpty && !memory.Equals(default(Memory<byte>)))
                throw new InvalidDataException("backed empty window");
            if (socket.Available != expected || calls != 1 || !ReferenceEquals(Reader(), reader) ||
                version != Version() || Field<int>(reader, "state", side) != 2)
                throw new InvalidDataException("expected the same quiet socket");
            return (version, memory.Length);
        }
        await Task.Delay(1, guard);
    }
}

async Task Get()
{
    await stream.WriteAsync("GET / HTTP/1.1\r\nHost: a\r\n\r\n"u8.ToArray(), guard);
    await Reply();
}

async Task Reply()
{
    string? status = await input.ReadLineAsync(guard);
    if (status?.StartsWith("HTTP/1.1 200 ", StringComparison.Ordinal) != true)
        throw new InvalidDataException("status");
    int lengths = 0;
    while (true)
    {
        string line = await input.ReadLineAsync(guard) ?? throw new EndOfStreamException();
        if (line.Length == 0) break;
        if (line == "Content-Length: 3") lengths++;
    }
    var body = new char[3];
    if (await input.ReadBlockAsync(body, guard) != body.Length) throw new EndOfStreamException();
    if (lengths != 1 || new string(body) != "abc") throw new InvalidDataException("body");
}
