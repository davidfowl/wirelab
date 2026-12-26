using System.Buffers.Text;
using System.Text;
using Http11;
using Simulation;

Console.WriteLine("kind,error,completion,timer,offset,cancel,token,outcome");
int failures = 0;
foreach (string kind in new[] { "producer", "connect", "upgrade" })
foreach (string error in new[] { "invalid", "io" })
foreach (string completion in new[] { "sync", "async", "resume" })
foreach (string timer in new[] { "held", "fired" })
foreach (int offset in new[] { -1, 0, 1 })
foreach (bool cancel in new[] { false, true })
{
    if (timer == "fired" && offset < 0) continue;
    // With a suspended callback a delivered cancellation can win WaitAsync
    // before the throw. Isolate elapsed time by keeping the token live.
    if (completion == "resume" && (cancel || timer != "held")) continue;
    if (!await Probe(kind, error, completion, timer, offset, cancel)) failures++;
}
if (failures != 0) Console.Error.WriteLine($"{failures} incorrect callback outcomes");
return failures == 0 ? 0 : 1;

static async Task<bool> Probe(string kind, string error, string completion, string timer, int offset, bool cancel)
{
    string request = kind switch
    {
        "producer" => "GET / HTTP/1.1\r\nHost: example.org\r\n\r\n",
        "connect" => "CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\n\r\n",
        _ => "GET / HTTP/1.1\r\nHost: example.org\r\nConnection: Upgrade\r\nUpgrade: chat\r\n\r\n"
    };
    using var host = new CancellationTokenSource();
    var clock = new ManualClock { HoldTimers = timer == "held" };
    using var peer = new Peer(request + "GET /next HTTP/1.1\r\nHost: example.org\r\n\r\n", clock);
    var metrics = new ServerMetrics();
    var limit = TimeSpan.FromMilliseconds(100);
    var options = new ServerOptions
    {
        TimeProvider = clock, Metrics = metrics, MaxRequests = 2,
        TunnelAuthority = "example.org:443", UpgradeProtocol = "chat",
        WriteTimeout = limit, HandoffTimeout = limit
    };
    int handlers = 0, callbacks = 0;
    bool fired = false, cancelled = false;
    var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    async ValueTask Resume(CancellationToken token)
    {
        await release.Task;
        await Fail(token);
    }

    ValueTask Start(CancellationToken token)
    {
        callbacks++;
        return completion == "resume" ? Resume(token) : Fail(token);
    }

    ValueTask Fail(CancellationToken token)
    {
        // The callback owns only the balance of the original deadline.
        var spent = TimeSpan.FromMilliseconds(kind == "producer" ? 20 : 40);
        if (clock.Elapsed != spent) throw new InvalidDataException("Wrong pre-callback budget");
        clock.Advance(limit - spent + TimeSpan.FromTicks(offset));
        fired = token.IsCancellationRequested;
        if (cancel) host.Cancel();
        cancelled = token.IsCancellationRequested;
        Exception failure = error == "io" ? new IOException() : new InvalidOperationException();
        // Return a faulted task so WaitAsync observes the callback failure
        // without racing an outstanding operation against cancellation.
        if (completion == "async") return ValueTask.FromException(failure);
        throw failure;
    }
    ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
    {
        handlers++;
        return new(kind switch
        {
            "producer" => HttpResponse.Stream((_, ct) => Start(ct)),
            "connect" => HttpResponse.AcceptTunnel((_, ct) => Start(ct)),
            _ => HttpResponse.AcceptUpgrade((_, ct) => Start(ct))
        });
    }

    try
    {
        var serving = HttpServer.ServeConnectionAsync(peer, options, Handle, host.Token);
        if (completion == "resume")
        {
            if (callbacks != 1 || serving.IsCompleted ||
                Enum.GetValues<ExchangeOutcome>().Any(o => metrics[o] != 0))
                throw new InvalidDataException("Expected a suspended callback");
            release.SetResult();
        }
        await serving.WaitAsync(TimeSpan.FromSeconds(10));
        throw new InvalidOperationException("Suppressed callback failure");
    }
    catch (Exception e) when (e is IOException or OperationCanceledException) { }

    if (handlers != 1 || callbacks != 1 || !peer.OnlyHead(kind))
        throw new InvalidDataException($"Incorrect commitment or successor for {kind}");
    if (clock.Elapsed != limit + TimeSpan.FromTicks(offset) || fired != (timer == "fired") ||
        cancelled != (fired || cancel))
        throw new InvalidDataException("Incorrect timer or cancellation schedule");
    var outcomes = Enum.GetValues<ExchangeOutcome>();
    if (outcomes.Sum(o => metrics[o]) != 1) throw new InvalidDataException("Expected one outcome");
    var observed = outcomes.Single(o => metrics[o] == 1);
    Console.WriteLine($"{kind},{error},{completion},{timer},{offset},{(cancel ? 1 : 0)},{(cancelled ? 1 : 0)},{observed}");
    var expected = cancel ? ExchangeOutcome.Cancelled :
        offset < 0 ? ExchangeOutcome.ApplicationFailed :
        kind == "producer" ? ExchangeOutcome.ResponseTimeout : ExchangeOutcome.HandoffTimeout;
    return observed == expected;
}

sealed class Peer(string input, ManualClock clock) : TestConnection(Encoding.ASCII.GetBytes(input))
{
    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        clock.Advance(TimeSpan.FromMilliseconds(20));
        return base.WriteAsync(buffer, token);
    }

    public override Task FlushAsync(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        clock.Advance(TimeSpan.FromMilliseconds(20));
        return Task.CompletedTask;
    }

    public bool OnlyHead(string kind)
    {
        var bytes = output.WrittenSpan;
        if (kind == "upgrade")
            return bytes.SequenceEqual("HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: chat\r\n\r\n"u8);
        var start = "HTTP/1.1 200 OK\r\nDate: "u8;
        return bytes.StartsWith(start) &&
            Utf8Parser.TryParse(bytes[start.Length..], out DateTimeOffset _, out int n, 'R') && n == 29 &&
            bytes[(start.Length + n)..].SequenceEqual(kind == "producer"
                ? "\r\nTransfer-Encoding: chunked\r\n\r\n"u8 : "\r\n\r\n"u8);
    }
}
