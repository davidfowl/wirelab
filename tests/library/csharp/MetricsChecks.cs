#nullable enable
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

// Compare every counter after each connection. A second count for one
// exchange, a missing count and a wrong category all fail.
static class MetricsChecks
{
    static readonly TimeSpan Short = TimeSpan.FromMilliseconds(150);
    const string Get = "GET / HTTP/1.1\r\nHost: a\r\n\r\n";
    const string Post = "POST / HTTP/1.1\r\nHost: a\r\n";

    static readonly RequestHandler Ok = (_, _) => ValueTask.FromResult(HttpResponse.Text("ok"));
    static readonly RequestHandler Wait = async (_, token) =>
    {
        await Task.Delay(Timeout.Infinite, token);
        return HttpResponse.Text("late");
    };

    static RequestHandler Stream(AsyncResponseBodyWriter body, int? length = null) =>
        (_, _) => ValueTask.FromResult(HttpResponse.Stream(body, length));

    static RequestHandler Tunnel(ServerHandoffHandler run) => (_, _) => ValueTask.FromResult(HttpResponse.AcceptTunnel(run));

    public static async Task Check()
    {
        var all = Schedules().ToArray();
        await Task.WhenAll(all);
        await Shared();
        await Stopping();
        Console.WriteLine($"{all.Length + 2} outcome schedules passed.");
    }

    static IEnumerable<Task> Schedules()
    {
        ExchangeOutcome completed = ExchangeOutcome.Completed, rejected = ExchangeOutcome.Rejected,
            application = ExchangeOutcome.ApplicationFailed, transport = ExchangeOutcome.TransportFailed;
        const string connect = "CONNECT a:1 HTTP/1.1\r\nHost: a:1\r\n\r\n";
        var tunnel = new ServerOptions { TunnelAuthority = "a:1" };

        // No request, no exchange.
        yield return Run("idle EOF", "", Ok);
        yield return Run("idle timeout", "", Ok, new() { HeaderTimeout = Short }, hold: true);
        yield return Run("idle reuse", Get, Ok, new() { HeaderTimeout = Short }, hold: true, expect: [completed]);

        yield return Run("pipeline", Get + Get + "GET / HTTP/1.1\r\n\r\n", Ok, expect: [completed, completed, rejected]);
        yield return Run("application 503", Get, (_, _) => ValueTask.FromResult(new HttpResponse(503)), expect: [completed]);
        yield return Run("bad line", "GET  / HTTP/1.1\r\n\r\n", Ok, expect: [rejected]);
        yield return Run("version", "GET / HTTP/2.0\r\n\r\n", Ok, expect: [rejected]);
        yield return Run("partial head", "GET / HT", Ok, expect: [rejected]);
        yield return Run("too large", Post + "Content-Length: 9\r\n\r\n", Ok, new() { MaxBodyBytes = 3 }, expect: [rejected]);
        yield return Run("truncated body", Post + "Content-Length: 4\r\n\r\nab", Ok, expect: [rejected]);
        yield return Run("bad pulled chunk", Post + "Transfer-Encoding: chunked\r\n\r\nx\r\n", null, reader: Drain, expect: [rejected]);

        yield return Run("header timeout", "GET / HT", Ok, new() { HeaderTimeout = Short }, hold: true,
            expect: [ExchangeOutcome.HeaderTimeout]);
        yield return Run("body timeout", Post + "Content-Length: 4\r\n\r\nab", Ok, new() { BodyTimeout = Short }, hold: true,
            expect: [ExchangeOutcome.BodyTimeout]);
        yield return Run("pulled body timeout", Post + "Content-Length: 4\r\n\r\nab", null, new() { BodyTimeout = Short },
            reader: Drain, hold: true, expect: [ExchangeOutcome.BodyTimeout]);
        yield return Run("pulled handler timeout", Post + "Content-Length: 4\r\n\r\nab", null, new() { HandlerTimeout = Short },
            reader: Drain, hold: true, expect: [ExchangeOutcome.HandlerTimeout]);
        yield return Run("caught body timeout", Post + "Content-Length: 4\r\n\r\nab", null, new() { BodyTimeout = Short },
            reader: async (_, body, _) => { try { await body.DrainAsync(); } catch (OperationCanceledException) { } return HttpResponse.Text("ok"); },
            hold: true, expect: [ExchangeOutcome.BodyTimeout]);
        yield return Run("handler timeout", Get, Wait, new() { HandlerTimeout = Short }, hold: true,
            expect: [ExchangeOutcome.HandlerTimeout]);
        yield return Run("producer timeout", Get, Stream(async (_, token) => await Task.Delay(Timeout.Infinite, token)),
            new() { WriteTimeout = Short }, hold: true, expect: [ExchangeOutcome.ResponseTimeout]);
        // The error surfaces after the deadline without passing through a cancelled wait.
        yield return Run("producer throws late", Get, Stream((_, _) => throw Late()), new() { WriteTimeout = Short },
            hold: true, expect: [ExchangeOutcome.ResponseTimeout]);
        yield return Run("tunnel throws late", connect, Tunnel((_, _) => throw Late()), tunnel with { HandoffTimeout = Short },
            hold: true, expect: [ExchangeOutcome.HandoffTimeout]);
        yield return Run("tunnel timeout", connect, Tunnel(async (_, token) => await Task.Delay(Timeout.Infinite, token)),
            tunnel with { HandoffTimeout = Short }, hold: true, expect: [ExchangeOutcome.HandoffTimeout]);

        yield return Run("handler throws", Get, (_, _) => throw new InvalidOperationException(), expect: [application]);
        // A failed upstream call has its own token. It is not our deadline.
        yield return Run("handler cancels itself", Get, (_, _) => throw new OperationCanceledException(), expect: [application]);
        yield return Run("invalid response", Get, (_, _) => ValueTask.FromResult(new HttpResponse(99)), expect: [application]);
        yield return Run("producer throws", Get, Stream((_, _) => throw new InvalidOperationException()), expect: [application]);
        yield return Run("producer file error", Get, Stream((_, _) => throw new IOException()), expect: [application]);
        yield return Run("producer cancels itself", Get, Stream((_, _) => throw new OperationCanceledException()), expect: [application]);
        yield return Run("producer stops short", Get, Stream((_, _) => ValueTask.CompletedTask, 4), expect: [application]);
        yield return Run("abandoned read", Post + "Content-Length: 4\r\n\r\nab", null, reader: async (_, body, _) =>
            {
                await body.ReadAsync(new byte[2]);
                _ = body.ReadAsync(new byte[2]).AsTask().ContinueWith(t => t.Exception, TaskScheduler.Default);
                return HttpResponse.Text("ok");
            }, hold: true, expect: [application]);
        yield return Run("tunnel completes", connect, Tunnel(async (channel, _) => await channel.WriteAsync("x"u8.ToArray())),
            tunnel, expect: [completed]);
        yield return Run("tunnel throws", connect, Tunnel((_, _) => throw new InvalidOperationException()), tunnel, expect: [application]);
        yield return Run("tunnel file error", connect, Tunnel((_, _) => throw new IOException()), tunnel, expect: [application]);
        yield return Run("tunnel abandons read", connect, Tunnel((channel, token) =>
            {
                _ = channel.ReadAsync(new byte[1]).AsTask().ContinueWith(t => t.Exception, TaskScheduler.Default);
                return ValueTask.CompletedTask;
            }), tunnel, hold: true, expect: [application]);

        yield return Run("reset during response", Get, Stream(async (body, _) =>
            {
                while (true) await body.WriteAsync(65536, span => span.Length);
            }), reset: true, expect: [transport]);
        yield return Run("reset during upload", Post + "Content-Length: 4\r\n\r\nab", null, reader: Drain, reset: true, expect: [transport]);
        yield return Run("reset during tunnel", connect, Tunnel(async (channel, _) =>
            {
                while (await channel.ReadAsync(new byte[1]) != 0) { }
            }), tunnel, reset: true, expect: [transport]);
        foreach (var cause in new[] { transport, ExchangeOutcome.ResponseTimeout, ExchangeOutcome.Cancelled })
        {
            yield return BlockedWrite(cause, abandon: true);
            yield return BlockedWrite(cause, abandon: false);
            if (cause != transport)
            {
                yield return BlockedWrite(cause, abandon: true, beforeReturn: true);
                yield return BlockedWrite(cause, abandon: true, cancelProducer: true);
                yield return BlockedWrite(cause, abandon: true, cancelProducer: true, asynchronous: true);
            }
        }
        yield return BlockedWrite(transport, abandon: false, swallow: true);
        foreach (var later in new[] { ExchangeOutcome.Cancelled, ExchangeOutcome.ResponseTimeout })
        {
            foreach (int offset in new[] { -1, 0, 1 })
            {
                yield return BlockedWrite(later, abandon: true, elapsedOffset: offset);
                yield return BlockedWrite(later, abandon: true, elapsedOffset: offset, foreign: true);
            }
            foreach (int offset in new[] { 0, 1 })
                yield return BlockedWrite(later, abandon: true, elapsedOffset: offset, checkDeadline: true);
        }
        yield return Run("caller cancels", Get, Wait, abort: true, expect: [ExchangeOutcome.Cancelled]);
    }

    sealed class HeldWrite() : TestConnection(Encoding.ASCII.GetBytes(Get + Get))
    {
        public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public int Writes;
        public bool LeaseIntact;

        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
        {
            if (++Writes != 2)
            {
                await base.WriteAsync(bytes, token);
                return;
            }
            // Even a cancelled write can still own the generated chunk until
            // its transport finishes. Returning the pooled buffer clears it.
            await Release.Task;
            LeaseIntact = bytes.Span.SequenceEqual("3\r\nabc\r\n"u8);
            token.ThrowIfCancellationRequested();
            throw new IOException("second write failed");
        }
    }

    internal static async Task BlockedWrite(ExchangeOutcome cause, bool abandon,
        bool beforeReturn = false, bool swallow = false, bool cancelProducer = false, bool asynchronous = false,
        int? elapsedOffset = null, bool checkDeadline = false, bool foreign = false)
    {
        string name = $"blocked write {cause}, abandon={abandon}, beforeReturn={beforeReturn}, swallow={swallow}, cancelProducer={cancelProducer}, asynchronous={asynchronous}, offset={elapsedOffset}, checkDeadline={checkDeadline}, foreign={foreign}";
        var clock = new Simulation.ManualClock();
        var metrics = new ServerMetrics();
        using var stop = new CancellationTokenSource();
        using var stream = new HeldWrite();
        var options = new ServerOptions { Metrics = metrics, TimeProvider = clock, WriteTimeout = Short };
        int calls = 0;
        Task? write = null;
        OperationCanceledException? original = null;
        CancellationToken supplied = default;

        static async ValueTask IgnoreFailure(Task task)
        {
            try { await task; }
            catch (IOException) { }
        }

        void Interrupt()
        {
            if (cause == ExchangeOutcome.Cancelled) stop.Cancel();
            if (cause == ExchangeOutcome.ResponseTimeout) clock.Advance(Short);
        }

        var serving = HttpServer.ServeConnectionAsync(stream, options, (_, _) =>
        {
            calls++;
            return ValueTask.FromResult(HttpResponse.Stream((body, token) =>
            {
                write = body.WriteAsync(3, span => { "abc"u8.CopyTo(span); return 3; }).AsTask();
                if (elapsedOffset is int delta)
                {
                    supplied = token;
                    clock.HoldTimers = true;
                    clock.Advance(Short + TimeSpan.FromTicks(delta));
                    if (!token.CanBeCanceled || token.IsCancellationRequested)
                        throw new InvalidDataException("Expected a live response token");
                    // A normal return runs ResponseDeadline.Check in ProduceAsync.
                    if (checkDeadline) return ValueTask.CompletedTask;
                    original = new OperationCanceledException(foreign ? new CancellationToken(true) : token);
                    throw original;
                }
                if (beforeReturn) Interrupt();
                if (cancelProducer)
                {
                    if (asynchronous) return ValueTask.FromCanceled(new CancellationToken(true));
                    throw new OperationCanceledException("Producer stopped");
                }
                if (swallow) return IgnoreFailure(write);
                return abandon ? ValueTask.CompletedTask : new ValueTask(write);
            }));
        }, stop.Token);

        // The read, handler, head write and producer invocation all run
        // synchronously until the second write or its cleanup suspends.
        clock.HoldTimers = false;
        if (!beforeReturn) Interrupt();
        if (elapsedOffset != null && !supplied.IsCancellationRequested)
            throw new InvalidDataException("Missing late interruption");
        if (write == null || write.IsCompleted || serving.IsCompleted || stream.Writes != 2)
            throw new InvalidDataException($"{name}: missing outstanding transport lease");
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            if (metrics[outcome] != 0)
                throw new InvalidDataException($"{name}: counted {outcome} before write release");
        stream.Release.SetResult();
        try { await write; }
        catch (Exception error) when (error is IOException or OperationCanceledException) { }
        try { await serving.WaitAsync(TimeSpan.FromSeconds(10)); }
        catch (OperationCanceledException error) when (elapsedOffset != null)
        {
            if (error.CancellationToken != (original?.CancellationToken ?? supplied) || (original != null && error != original))
                throw new InvalidDataException("Replaced producer exception");
        }
        catch (Exception error) when (error is IOException or OperationCanceledException) { }
        if ((cancelProducer || elapsedOffset != null) && !serving.IsCanceled)
            throw new InvalidDataException($"{name}: lost producer cancellation on borrowed stream");
        if (write.IsCompletedSuccessfully || serving.IsCompletedSuccessfully || !stream.LeaseIntact ||
            calls != 1 || stream.Writes != 2)
            throw new InvalidDataException($"{name}: premature reuse, missing failure or successor");
        Equal(name, metrics, elapsedOffset is >= 0 && !foreign ? ExchangeOutcome.ResponseTimeout :
            abandon && !beforeReturn ? ExchangeOutcome.ApplicationFailed : cause);
    }

    static Exception Late()
    {
        Thread.Sleep(3 * Short);
        return new InvalidOperationException();
    }

    static async ValueTask<HttpResponse> Drain(HttpRequest request, HttpRequestBody body, CancellationToken token)
    {
        await body.DrainAsync();
        return HttpResponse.Text("ok");
    }

    static async Task<(Socket Client, Socket Server)> Pair()
    {
        using var listener = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        listener.Bind(new IPEndPoint(IPAddress.Loopback, 0));
        listener.Listen();
        var client = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        await client.ConnectAsync(listener.LocalEndPoint!);
        return (client, await listener.AcceptAsync());
    }

    static async Task Run(string name, string input, RequestHandler? handler, ServerOptions? options = null,
        StreamingRequestHandler? reader = null, bool hold = false, bool reset = false, bool abort = false,
        params ExchangeOutcome[] expect)
    {
        var metrics = new ServerMetrics();
        options = (options ?? new()) with { Metrics = metrics };
        using var stop = new CancellationTokenSource();
        var (client, server) = await Pair();
        using (client)
        using (server)
        {
            // Send first. A short deadline must not expire before the input arrives.
            await client.SendAsync(Encoding.ASCII.GetBytes(input));
            var stream = new NetworkStream(server);
            var serving = reader == null ? HttpServer.ServeConnectionAsync(stream, options, handler!, stop.Token)
                : HttpServer.ServeConnectionAsync(stream, options, reader, stop.Token);
            if (reset || abort) await Task.Delay(Short);
            if (reset)
            {
                client.LingerState = new(true, 0);
                client.Close();
            }
            else if (abort) stop.Cancel();
            else if (!hold) client.Shutdown(SocketShutdown.Send);
            try { await serving.WaitAsync(TimeSpan.FromSeconds(10)); }
            catch (Exception error) when (error is IOException or OperationCanceledException or SocketException) { }
        }
        Equal(name, metrics, expect);
    }

    // One reservation holds the whole budget. The second upload has to be refused.
    static async Task Shared()
    {
        var metrics = new ServerMetrics();
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        int port = FreePort();
        using var stop = new CancellationTokenSource();
        var listener = HttpServer.ListenGracefullyAsync(new()
        {
            Port = port, MaxBodyBytes = 4, MaxBufferedBodyBytes = 4, Metrics = metrics
        }, async (_, _) =>
        {
            entered.SetResult();
            await release.Task;
            return HttpResponse.Text("ok");
        }, stop.Token);
        using var first = new TcpClient();
        await first.ConnectAsync(IPAddress.Loopback, port);
        first.Client.Send(Encoding.ASCII.GetBytes(Post + "Content-Length: 4\r\n\r\ndata"));
        await entered.Task;
        using var second = new TcpClient();
        await second.ConnectAsync(IPAddress.Loopback, port);
        second.Client.Send(Encoding.ASCII.GetBytes(Post + "Content-Length: 4\r\n\r\n"));
        await second.GetStream().ReadExactlyAsync(new byte[1]);
        Equal("overload while the first runs", metrics, ExchangeOutcome.Overloaded);
        release.SetResult();
        await first.GetStream().ReadExactlyAsync(new byte[1]);
        stop.Cancel();
        await listener;
        Equal("overload", metrics, ExchangeOutcome.Overloaded, ExchangeOutcome.Completed);
    }

    // Stop closes an idle connection silently, ends a partial head at once and
    // cancels a stuck handler at the shared deadline.
    static async Task Stopping()
    {
        var metrics = new ServerMetrics();
        int port = FreePort(), entered = 0;
        var ready = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        using var stop = new CancellationTokenSource();
        var listener = HttpServer.ListenGracefullyAsync(new() { Port = port, ShutdownTimeout = Short, Metrics = metrics },
            (request, token) =>
            {
                if (request.Path == "/probe") return Ok(request, token);
                if (Interlocked.Increment(ref entered) == 1) ready.SetResult();
                return Wait(request, token);
            }, stop.Token);
        using TcpClient idle = new(), partial = new(), stuck = new();
        foreach (var (peer, suffix) in new[] { (idle, ""), (partial, "GET / HT") })
        {
            await peer.ConnectAsync(IPAddress.Loopback, port);
            peer.Client.Send(Encoding.ASCII.GetBytes(Get.Replace("/ ", "/probe ") + suffix));
            await peer.GetStream().ReadExactlyAsync(new byte[1]);
        }
        await stuck.ConnectAsync(IPAddress.Loopback, port);
        stuck.Client.Send(Encoding.ASCII.GetBytes(Get));
        await ready.Task;
        await Task.Delay(Short);
        stop.Cancel();
        if (await listener != ShutdownResult.TimedOut) throw new InvalidDataException("Expected an expired drain");
        Equal("shutdown", metrics, ExchangeOutcome.Completed, ExchangeOutcome.Completed,
            ExchangeOutcome.Cancelled, ExchangeOutcome.Cancelled);
    }

    // Only evidence/check-stop-window.py inserts the call to Sample into
    // the admission check. Both schedules use the real listener stop token.
    public static async Task StopWindow(bool before)
    {
        int port = FreePort(), samples = 0, calls = 0;
        using var stop = new CancellationTokenSource();
        var metrics = new ServerMetrics();
        bool Sample(CancellationToken draining)
        {
            samples++;
            if (before) stop.Cancel();
            bool stopped = draining.IsCancellationRequested;
            if (!before) stop.Cancel();
            return stopped;
        }

        AppContext.SetData("Http11.SampleStop", (Func<CancellationToken, bool>)Sample);
        var listener = HttpServer.ListenGracefullyAsync(new() { Port = port, Metrics = metrics },
            (request, token) =>
            {
                calls++;
                return Ok(request, token);
            }, stop.Token);
        using var peer = new TcpClient();
        await peer.ConnectAsync(IPAddress.Loopback, port);
        var stream = peer.GetStream();
        await stream.WriteAsync(Encoding.ASCII.GetBytes(Get));
        peer.Client.Shutdown(SocketShutdown.Send);
        if (await listener != ShutdownResult.Drained || samples != 1)
            throw new InvalidDataException("Expected one admission sample and a clean drain");
        if (calls != (before ? 0 : 1))
            throw new InvalidDataException($"Handler calls: {calls}, expected {(before ? 0 : 1)}");
        Equal("admission", metrics, before ? ExchangeOutcome.Cancelled : ExchangeOutcome.Completed);
        // Leave room beyond the expected reply so success requires EOF.
        byte[] response = new byte[256];
        int count = await stream.ReadAtLeastAsync(response, response.Length, throwOnEndOfStream: false);
        const string expected = "Connection: close\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: 2\r\n\r\nok";
        ReadOnlySpan<byte> bytes = response.AsSpan(0, count);
        if (!before) bytes = ResponseWriterChecks.Reply(bytes, false, expected);
        if (!bytes.IsEmpty) throw new InvalidDataException("Unexpected bytes at shutdown");
    }

    internal static int FreePort()
    {
        using var socket = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        socket.Bind(new IPEndPoint(IPAddress.Loopback, 0));
        return ((IPEndPoint)socket.LocalEndPoint!).Port;
    }

    static void Equal(string name, ServerMetrics metrics, params ExchangeOutcome[] expect)
    {
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
        {
            long wanted = expect.Count(x => x == outcome);
            if (metrics[outcome] != wanted)
                throw new InvalidDataException($"{name}: {outcome} was {metrics[outcome]}, expected {wanted}. All: " +
                    string.Join(", ", Enum.GetValues<ExchangeOutcome>().Where(o => metrics[o] != 0).Select(o => $"{o}={metrics[o]}")));
        }
    }
}
