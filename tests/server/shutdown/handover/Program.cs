using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

if (args is [var descriptor, "o" or "n"])
{
    await Sockets.Child(int.Parse(descriptor), args[1]);
    return;
}

if (args is [var fd, "plan", "o" or "n", var interval])
{
    await Sockets.PlanChild(int.Parse(fd), args[2], int.Parse(interval));
    return;
}

await Timing.CheckAsync();
await Sockets.Plans();
await Sockets.Projected();
await Sockets.SilentPeer();
await Sockets.FinishPreparedHead();
await Sockets.SpareSlot();
foreach (bool streaming in new[] { false, true })
{
    await Sockets.Overlap(streaming, prepare: false);
    await Sockets.Overlap(streaming, prepare: true);
    await Sockets.Pipeline(streaming);
}
Console.WriteLine("Original sockets, queued replacement, direct stop and pipelined successor passed.");
if (args is ["--measure"] or ["--measure", "--hold-open"])
    await Sockets.Compare(args.Length == 2);
else if (args.Length != 0) throw new ArgumentException("Expected --measure [--hold-open]");

static partial class Sockets
{
    static readonly TimeSpan Watchdog = TimeSpan.FromSeconds(15);
    static readonly TimeSpan Preparation = TimeSpan.FromSeconds(5);
    static readonly ServerOptions Options = new() { MaxConnections = 1, ShutdownTimeout = Preparation };
    static readonly byte[] Partial = "GET /a HTTP/1.1\r\nHost: a\r\nConnection: close\r\n"u8.ToArray();
    static readonly byte[] End = "\r\n"u8.ToArray();
    static readonly byte[] Complete = [.. Partial, .. End];
    static readonly byte[] Next = "GET /b HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8.ToArray();

    static TcpListener Listen()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        return listener;
    }

    static async Task<TcpClient> Queue(TcpListener listener, byte[]? bytes = null)
    {
        var client = new TcpClient(AddressFamily.InterNetwork) { NoDelay = true };
        try
        {
            await client.ConnectAsync((IPEndPoint)listener.LocalEndpoint).WaitAsync(Watchdog);
            if (bytes != null) await client.GetStream().WriteAsync(bytes);
            if (!listener.Pending()) throw new InvalidDataException("No queued client");
            return client;
        }
        catch
        {
            client.Dispose();
            throw;
        }
    }

    static async Task Accepted(TcpListener listener, Task serving)
    {
        using var timeout = new CancellationTokenSource(Watchdog);
        while (listener.Pending())
        {
            if (serving.IsCompleted) throw new InvalidDataException("Exited before accepting");
            await Task.Delay(1, timeout.Token);
        }
    }

    // One small response and EOF. Never let a partial response count as a clean miss.
    static async Task<bool> Reply(TcpClient client, string expected)
    {
        using var timeout = new CancellationTokenSource(Watchdog);
        byte[] bytes = new byte[2048];
        int used = 0;
        while (used < bytes.Length)
        {
            int count;
            try { count = await client.GetStream().ReadAsync(bytes.AsMemory(used), timeout.Token); }
            catch (IOException ex) when (used == 0 && ex.InnerException is SocketException { SocketErrorCode: SocketError.ConnectionReset })
            {
                return false;
            }
            if (count == 0) break;
            used += count;
        }
        if (used == 0) return false;
        var wire = Encoding.ASCII.GetString(bytes, 0, used);
        if (used == bytes.Length || !wire.StartsWith("HTTP/1.1 200 OK\r\n", StringComparison.Ordinal)
            || !wire.Contains($"\r\nContent-Length: {expected.Length}\r\n", StringComparison.OrdinalIgnoreCase)
            || !wire.EndsWith("\r\n\r\n" + expected, StringComparison.Ordinal)
            || wire.IndexOf("\r\n\r\n", StringComparison.Ordinal) != used - 4 - expected.Length)
            throw new InvalidDataException("Wrong or incomplete response");
        return true;
    }

    static Task<ShutdownResult> Start(Socket socket, bool streaming, RequestHandler handler,
        CancellationTokenSource? prepare, CancellationTokenSource stop, TimeSpan interval)
    {
        if (streaming)
        {
            StreamingRequestHandler stream = (request, _, token) => handler(request, token);
            return prepare == null
                ? HttpServer.ListenGracefullyAsync(socket, Options, stream, stop.Token)
                : HttpServer.ListenGracefullyAsync(socket, Options, stream, prepare.Token, interval, stop.Token);
        }
        return prepare == null
            ? HttpServer.ListenGracefullyAsync(socket, Options, handler, stop.Token)
            : HttpServer.ListenGracefullyAsync(socket, Options, handler, prepare.Token, interval, stop.Token);
    }

    static async Task Drained(Task<ShutdownResult> serving)
    {
        if (await serving.WaitAsync(Watchdog) != ShutdownResult.Drained)
            throw new InvalidDataException("Grace expired");
    }

    // Compare with Go TestServerShutdownStateNew. An already accepted
    // peer need never send anything. The host chooses the interval here.
    public static async Task SilentPeer()
    {
        using var listener = Listen();
        using var peer = await Queue(listener);
        using var pause = new CancellationTokenSource();
        var clock = new Simulation.ManualClock();
        var interval = TimeSpan.FromMilliseconds(40);
        int calls = 0;
        var serving = HttpServer.ListenGracefullyAsync(listener.Server, Options with { TimeProvider = clock },
            (_, _) =>
            {
                Interlocked.Increment(ref calls);
                return ValueTask.FromResult(HttpResponse.Text("?"));
            }, pause.Token, interval, CancellationToken.None);
        await Accepted(listener, serving);
        pause.Cancel();
        clock.Advance(interval - TimeSpan.FromTicks(1));
        if (serving.IsCompleted) throw new InvalidDataException("Retired silent peer before expiry");
        clock.Advance(TimeSpan.FromTicks(1));
        if (await Reply(peer, "?")) throw new InvalidDataException("Replied to an empty connection");
        peer.Dispose();
        await Drained(serving);
        if (calls != 0) throw new InvalidDataException("Dispatched an empty connection");
    }

    // Preparation keeps already accepted heads eligible until the deadline.
    // A timer reported one tick early must still let the final CRLF arrive.
    public static async Task FinishPreparedHead()
    {
        using var listener = Listen();
        using var peer = await Queue(listener, Partial);
        using var pause = new CancellationTokenSource();
        var clock = new Simulation.ManualClock();
        var interval = TimeSpan.FromMilliseconds(40);
        var serving = HttpServer.ListenGracefullyAsync(listener.Server, Options with { TimeProvider = clock },
            (request, _) => ValueTask.FromResult(HttpResponse.Text(request.Path == "/a" ? "A" : "?")),
            pause.Token, interval, CancellationToken.None);
        await Accepted(listener, serving);
        pause.Cancel();
        clock.Advance(interval - TimeSpan.FromTicks(1));
        clock.FireEarly(interval);
        await peer.GetStream().WriteAsync(End);
        if (!await Reply(peer, "A")) throw new InvalidDataException("Lost head before preparation expired");
        peer.Dispose();
        await Drained(serving);
    }

    // Leave a second slot available to accept. This client connects
    // only after the host has signalled preparation, while A still has
    // a handler in flight. A missing cancellation lets A steal B's work.
    public static async Task SpareSlot()
    {
        using var listener = Listen();
        using var peer = await Queue(listener, Complete);
        using var pause = new CancellationTokenSource();
        using var stopA = new CancellationTokenSource();
        using var stopB = new CancellationTokenSource();
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        int calls = 0;
        var old = HttpServer.ListenGracefullyAsync(listener.Server, Options with { MaxConnections = 2 },
            async (req, token) =>
            {
                Interlocked.Increment(ref calls);
                entered.TrySetResult();
                await release.Task.WaitAsync(token);
                return HttpResponse.Text("A");
            }, pause.Token, Preparation, stopA.Token);
        await entered.Task.WaitAsync(Watchdog);
        pause.Cancel();
        using var queued = await Queue(listener, Next);
        // Do not start B until A has also released its original slot.
        release.SetResult();
        if (!await Reply(peer, "A")) throw new InvalidDataException("Active reply lost");
        peer.Dispose();
        await Drained(old);
        if (calls != 1 || !listener.Pending()) throw new InvalidDataException("A took the next client");
        var replacement = Start(listener.Server, false, (_, _) => ValueTask.FromResult(HttpResponse.Text("B")),
            null, stopB, Preparation);
        if (!await Reply(queued, "B")) throw new InvalidDataException("Queue was not preserved");
        queued.Dispose();
        stopB.Cancel();
        await Drained(replacement);
    }

    // The occupied slot makes the queue boundary deterministic. B answers
    // first. Only then does the original client complete the head on A.
    public static async Task Overlap(bool streaming, bool prepare)
    {
        using var listener = Listen();
        using var a = await Queue(listener, Partial);
        using var pause = new CancellationTokenSource();
        using var stopA = new CancellationTokenSource();
        using var stopB = new CancellationTokenSource();
        int oldCalls = 0, newCalls = 0;
        var old = Start(listener.Server, streaming, (req, _) =>
        {
            Interlocked.Increment(ref oldCalls);
            return ValueTask.FromResult(HttpResponse.Text(req.Path == "/a" ? "A" : "?"));
        }, prepare ? pause : null, stopA, Preparation);
        await Accepted(listener, old);
        using var b = await Queue(listener, Next);
        if (prepare) pause.Cancel();
        else stopA.Cancel();
        var replacement = Start(listener.Server, streaming, (req, _) =>
        {
            Interlocked.Increment(ref newCalls);
            return ValueTask.FromResult(HttpResponse.Text(req.Path == "/b" ? "B" : "?"));
        }, null, stopB, Preparation);
        if (!await Reply(b, "B")) throw new InvalidDataException("B lost the queued request");
        if (prepare) await a.GetStream().WriteAsync(End);
        if (await Reply(a, "A") != prepare) throw new InvalidDataException("A first reply");
        // A must relinquish accepts without a separate stop when the last peer exits.
        await Drained(old);
        stopB.Cancel();
        await Drained(replacement);
        if (oldCalls != (prepare ? 1 : 0) || newCalls != 1)
            throw new InvalidDataException("Wrong generation or duplicate dispatch");
    }

    public static async Task Pipeline(bool streaming)
    {
        using var listener = Listen();
        using var a = await Queue(listener, "GET /a HTTP/1.1\r\nHost: a\r\n\r\n"u8.ToArray());
        using var pause = new CancellationTokenSource();
        using var stop = new CancellationTokenSource();
        var inside = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        int calls = 0;
        var serving = Start(listener.Server, streaming, async (req, token) =>
        {
            Interlocked.Increment(ref calls);
            inside.TrySetResult();
            await release.Task.WaitAsync(token);
            return HttpResponse.Text(req.Path == "/a" ? "A" : "?");
        }, pause, stop, Preparation);
        await inside.Task.WaitAsync(Watchdog);
        pause.Cancel();
        await a.GetStream().WriteAsync(Next);
        stop.Cancel();
        release.SetResult();
        if (!await Reply(a, "A")) throw new InvalidDataException("Admitted reply lost");
        await Drained(serving);
        if (calls != 1) throw new InvalidDataException("Pipelined successor dispatched after stop");
    }

    // Paired schedules alternate order. Each starts a fresh invocation
    // within this process. Neither arm waits for a handler before signalling.
    public static async Task Compare(bool holdOpen)
    {
        const int pairs = 32;
        var interval = TimeSpan.FromMilliseconds(25);
        Console.WriteLine("pair,preparation_ms,send_to_signal_us,signal_to_read_us,signal_to_exit_us,calls,reply");
        for (int pair = 0; pair < pairs; pair++)
        {
            foreach (bool prepare in new[] { pair % 2 == 0, pair % 2 != 0 })
            {
                using var listener = Listen();
                using var peer = await Queue(listener);
                using var pause = new CancellationTokenSource();
                using var stop = new CancellationTokenSource();
                int calls = 0;
                var serving = Start(listener.Server, false, (req, _) =>
                {
                    Interlocked.Increment(ref calls);
                    return ValueTask.FromResult(HttpResponse.Text(req.Path == "/a" ? "A" : "?"));
                }, prepare ? pause : null, stop, interval);
                await Accepted(listener, serving);
                await peer.GetStream().WriteAsync(Complete);
                long sent = Stopwatch.GetTimestamp();
                var signal = prepare ? pause : stop;
                long signalled = Stopwatch.GetTimestamp();
                signal.Cancel();
                bool answered = await Reply(peer, "A");
                long read = Stopwatch.GetTimestamp();
                if (!holdOpen) peer.Dispose();
                await Drained(serving);
                long exit = Stopwatch.GetTimestamp();
                if (calls != (answered ? 1 : 0)) throw new InvalidDataException("Handler and reply disagree");
                Console.WriteLine(FormattableString.Invariant(
                    $"{pair},{(prepare ? interval.TotalMilliseconds : 0)},{Stopwatch.GetElapsedTime(sent, signalled).TotalMicroseconds:F1},{Stopwatch.GetElapsedTime(signalled, read).TotalMicroseconds:F1},{Stopwatch.GetElapsedTime(signalled, exit).TotalMicroseconds:F1},{calls},{(answered ? 1 : 0)}"));
            }
        }
    }
}
