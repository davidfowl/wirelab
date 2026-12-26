using System.Text;
using Http11;
using Simulation;

Console.WriteLine("kind,offset,outcome");
int failures = 0;
foreach (string kind in new[] { "producer", "connect", "upgrade" })
foreach (int offset in new[] { -1, 0 })
{
    ExchangeOutcome observed = await Drain(kind, offset);
    Console.WriteLine($"{kind},{offset},{observed}");
    var expected = offset < 0 ? ExchangeOutcome.ApplicationFailed :
        kind == "producer" ? ExchangeOutcome.ResponseTimeout : ExchangeOutcome.HandoffTimeout;
    if (observed != expected) failures++;
}
if (failures != 0) Console.Error.WriteLine($"{failures} incorrect outcomes after drain");
return failures == 0 ? 0 : 1;

static async Task<ExchangeOutcome> Drain(string kind, int offset)
{
    string request = kind switch
    {
        "producer" => "GET / HTTP/1.1\r\nHost: example.org\r\n\r\n",
        "connect" => "CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\n\r\n",
        _ => "GET / HTTP/1.1\r\nHost: example.org\r\nConnection: Upgrade\r\nUpgrade: chat\r\n\r\n"
    };
    using var peer = new HeldWrite(request + "GET /next HTTP/1.1\r\nHost: example.org\r\n\r\n", kind);
    using var host = new CancellationTokenSource();
    var clock = new ManualClock { HoldTimers = true };
    var metrics = new ServerMetrics();
    var limit = TimeSpan.FromMilliseconds(100);
    var options = new ServerOptions
    {
        TimeProvider = clock, Metrics = metrics, MaxRequests = 2,
        TunnelAuthority = "example.org:443", UpgradeProtocol = "chat",
        WriteTimeout = limit, HandoffTimeout = limit
    };

    int handlers = 0;
    Task? write = null;
    bool liveAtThrow = false;
    ValueTask Fail(ValueTask operation, CancellationToken token)
    {
        write = operation.AsTask();
        clock.Advance(limit + TimeSpan.FromTicks(offset));
        liveAtThrow = token.CanBeCanceled && !token.IsCancellationRequested;
        throw new InvalidOperationException("Callback failed while the transport still owned its bytes");
    }
    ValueTask Owner(ServerHandoff channel, CancellationToken token) =>
        Fail(channel.WriteAsync("abc"u8.ToArray()), token);

    var serving = HttpServer.ServeConnectionAsync(peer, options, (_, _) =>
    {
        handlers++;
        return ValueTask.FromResult(kind switch
        {
            "producer" => HttpResponse.Stream((body, token) =>
                Fail(body.WriteAsync(3, span => { "abc"u8.CopyTo(span); return 3; }), token)),
            "connect" => HttpResponse.AcceptTunnel(Owner),
            _ => HttpResponse.AcceptUpgrade(Owner)
        });
    }, host.Token);

    // All calls through the throwing callback are synchronous. The server
    // must join the write before publishing the outcome or releasing its lease.
    var outcomes = Enum.GetValues<ExchangeOutcome>();
    void CheckPending()
    {
        if (!liveAtThrow || write is not { IsCompleted: false } || serving.IsCompleted ||
            handlers != 1 || peer.Writes != 2 || !peer.Intact || outcomes.Any(o => metrics[o] != 0))
            throw new InvalidDataException($"{kind} {offset}: lost lease or premature outcome");
    }
    CheckPending();
    clock.Advance(TimeSpan.FromTicks(2));
    host.Cancel();
    CheckPending();
    peer.Release.SetResult();
    try { await write!; }
    catch (OperationCanceledException) { }
    try { await serving; }
    catch (IOException) { }

    if (!write!.IsCanceled || !serving.IsFaulted || !peer.IntactAtRelease ||
        handlers != 1 || peer.Writes != 2 || outcomes.Sum(o => metrics[o]) != 1)
        throw new InvalidDataException($"{kind} {offset}: unexpected completion or successor");
    return outcomes.Single(o => metrics[o] == 1);
}

sealed class HeldWrite(string input, string kind) : TestConnection(Encoding.ASCII.GetBytes(input))
{
    public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
    ReadOnlyMemory<byte> pending;
    public int Writes;
    public bool IntactAtRelease;
    public bool Intact => pending.Span.SequenceEqual(kind == "producer" ? "3\r\nabc\r\n"u8 : "abc"u8);

    public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
    {
        if (++Writes != 2)
        {
            await base.WriteAsync(bytes, token);
            return;
        }
        pending = bytes;
        await Release.Task;
        IntactAtRelease = Intact;
        pending = default;
        token.ThrowIfCancellationRequested();
    }
}
