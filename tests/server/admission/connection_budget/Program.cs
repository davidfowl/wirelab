using System.Net;
using System.Net.Sockets;
using Http11;

// #448. Ticks count observations of one host's shared pool, not elapsed time.
var budget = new ConnectionBudget(5);
var options = new ServerOptions { MaxConnections = 2, ConnectionBudget = budget };
if (budget.Capacity != 5 || budget.Available != 5)
    throw new InvalidDataException("Expected five free slots at startup");

Console.WriteLine("""
    trace "connection budget"
      from scenario 1 seed 0
      observes first, second, hosted, refused, draining, cancelled, shortfall, stopped, finished, failed_bind
      expect holds
    """);
int tick = 0;
void Mark(string name, int expected, int? observed = null)
{
    int free = observed ?? budget.Available;
    Console.WriteLine($"  {name}({free}) {++tick}");
    if (free != expected)
        throw new InvalidDataException($"{name} expected {expected} free slots, got {free}");
}

using var watchdog = new CancellationTokenSource(TimeSpan.FromSeconds(10));
var deadline = watchdog.Token;
using var first = new TcpListener(IPAddress.Loopback, 0);
using var second = new TcpListener(IPAddress.Loopback, 0);
using var spare = new TcpListener(IPAddress.Loopback, 0);
first.Start();
second.Start();
spare.Start();

using var drain = new CancellationTokenSource();
using var stop = new CancellationTokenSource();
using var cancel = new CancellationTokenSource();
using var stream = new PendingRead();
var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
RequestHandler reply = (_, _) => new(new HttpResponse(204));
try
{
    var graceful = HttpServer.ListenGracefullyAsync(first.Server, options, async (_, token) =>
    {
        entered.SetResult();
        await release.Task.WaitAsync(token);
        return new HttpResponse(204);
    }, drain.Token);
    var response = Get(first);
    await entered.Task.WaitAsync(deadline);
    Mark("first", 3);

    // Observe the second listener while it is serving, before its peer can leave.
    var serving = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
    var immediate = HttpServer.ListenAsync(second.Server, options, (request, token) =>
    {
        serving.SetResult(budget.Available);
        return reply(request, token);
    }, stop.Token);
    await Get(second);
    Mark("second", 1, await serving.Task.WaitAsync(deadline));

    var hosted = HttpServer.ServeConnectionAsync(stream, options, reply, cancel.Token);
    await stream.Reading.Task.WaitAsync(deadline);
    Mark("hosted", 0);

    using var refused = new PendingRead(block: false);
    await Refused(() => HttpServer.ServeConnectionAsync(refused, options, reply, deadline));
    if (refused.Touched || refused.Disposed)
        throw new InvalidDataException("Server used or closed the refused stream");
    Mark("refused", 0);

    drain.Cancel();
    if (graceful.IsCompleted) throw new InvalidDataException("Drain ended with a handler still active");
    Mark("draining", 0);

    await Cancel(cancel, hosted);
    if (stream.Disposed) throw new InvalidDataException("Server closed the cancelled stream");
    Mark("cancelled", 1);

    // One slot cannot fund a two-slot listener. Its queue still belongs to the host.
    using var queued = new TcpClient(AddressFamily.InterNetwork);
    await queued.ConnectAsync((IPEndPoint)spare.LocalEndpoint, deadline);
    await Refused(() => HttpServer.ListenAsync(spare.Server, options, reply, deadline));
    using var accepted = await spare.AcceptSocketAsync(deadline);
    if (!queued.Client.LocalEndPoint!.Equals(accepted.RemoteEndPoint))
        throw new InvalidDataException("Refused listener lost the queued peer");
    Mark("shortfall", 1);

    await Cancel(stop, immediate);
    Mark("stopped", 3);

    release.SetResult();
    await response;
    if (await graceful.WaitAsync(deadline) != ShutdownResult.Drained)
        throw new InvalidDataException("First listener did not drain");
    Mark("finished", 5);

    var occupied = options with { Port = ((IPEndPoint)spare.LocalEndpoint).Port };
    try
    {
        await HttpServer.ListenAsync(occupied, reply, deadline).WaitAsync(deadline);
        throw new InvalidDataException("Bound an occupied port");
    }
    catch (SocketException error) when (error.SocketErrorCode == SocketError.AddressAlreadyInUse) { }
    Mark("failed_bind", 5);

    using var eof = new PendingRead(block: false);
    await HttpServer.ServeConnectionAsync(eof, options, reply, deadline).WaitAsync(deadline);
    if (!eof.Touched || eof.Disposed || budget.Available != budget.Capacity)
        throw new InvalidDataException("Hosted EOF lost a slot or stream ownership");
}
finally
{
    release.TrySetResult();
    drain.Cancel();
    stop.Cancel();
    cancel.Cancel();
    watchdog.Cancel();
}

async Task Get(TcpListener listener)
{
    using var client = new TcpClient();
    await client.ConnectAsync((IPEndPoint)listener.LocalEndpoint, deadline);
    await client.GetStream().WriteAsync("GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"u8.ToArray(), deadline);
    using var reader = new StreamReader(client.GetStream());
    string response = await reader.ReadToEndAsync(deadline);
    if (!response.StartsWith("HTTP/1.1 204 ", StringComparison.Ordinal))
        throw new InvalidDataException($"Expected 204, got {response}");
}

async Task Refused(Func<Task> start)
{
    try { await start().WaitAsync(deadline); }
    catch (ConnectionBudgetExceededException) { return; }
    throw new InvalidDataException("Expected a connection budget refusal");
}

async Task Cancel(CancellationTokenSource source, Task operation)
{
    if (operation.IsCompleted) throw new InvalidDataException("Operation ended before cancellation");
    source.Cancel();
    try { await operation.WaitAsync(deadline); }
    catch (OperationCanceledException) when (operation.IsCanceled) { return; }
    throw new InvalidDataException("Expected cancellation");
}

sealed class PendingRead(bool block = true) : Stream
{
    public readonly TaskCompletionSource Reading = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public bool Touched { get; private set; }
    public bool Disposed { get; private set; }

    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
    public override void Flush() => Touched = true;
    public override int Read(byte[] buffer, int offset, int count) { Touched = true; return 0; }
    public override void Write(byte[] buffer, int offset, int count) => Touched = true;

    protected override void Dispose(bool disposing)
    {
        Disposed = true;
        base.Dispose(disposing);
    }

    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        Touched = true;
        if (!block) return 0;
        Reading.SetResult();
        await Task.Delay(Timeout.Infinite, token);
        return 0;
    }
}
