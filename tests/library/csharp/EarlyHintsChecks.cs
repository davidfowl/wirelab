#nullable enable
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

static class EarlyHintsChecks
{
    const string Style = "</style.css>; rel=preload; as=style";
    const string Script = "</app.js>; rel=preload; as=script";

    public static async Task Listen(int port)
    {
        using var listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        Console.WriteLine("ready");
        await HttpServer.ListenAsync(listener.Server, new ServerOptions(), (request, _) =>
        {
            if (request.Target == "/next") return ValueTask.FromResult(new HttpResponse(204));
            if (request.Target != "/hints" || (request.Method == "POST" && !request.Body.Span.SequenceEqual("abc"u8)))
                throw new InvalidDataException();
            return ValueTask.FromResult(HttpResponse.EarlyHints(Style, async token =>
            {
                if (await Console.In.ReadLineAsync(token) != "next") throw new InvalidDataException();
                return HttpResponse.EarlyHints(Script, async stop =>
                {
                    if (await Console.In.ReadLineAsync(stop) != "finish") throw new InvalidDataException();
                    return new HttpResponse(200, "hello"u8.ToArray());
                });
            }));
        });
    }

    const string First = "GET / HTTP/1.1\r\nHost: a\r\n\r\n";
    const string Legacy = "GET / HTTP/1.0\r\n\r\n";
    const string LegacyPost = "POST / HTTP/1.0\r\nContent-Length: 3\r\n\r\nabc";
    const string Post = "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\n\r\nabc";
    const string Expect = "POST / HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\nContent-Length: 3\r\n\r\nabc";
    const string Next = "GET /next HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n";
    const string Hint = "HTTP/1.1 103 Early Hints\r\nLink: " + Style + "\r\n\r\n";
    const string Grant = "HTTP/1.1 100 Continue\r\n\r\n";
    enum Fault { None, Write, Flush, Cancel, Timeout }

    sealed class Peer(string first, Fault fault = Fault.None, CancellationTokenSource? stop = null)
        : TestConnection(Encoding.ASCII.GetBytes(first + Next))
    {
        public int Flushes, Writes;
        public string Output => Encoding.ASCII.GetString(output.WrittenSpan);

        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
        {
            Writes++;
            if (fault == Fault.Write && Writes == 1)
            {
                await base.WriteAsync(bytes[..8], token);
                throw new IOException("Stopped writing a hint");
            }
            await base.WriteAsync(bytes, CancellationToken.None);
        }

        public override async Task FlushAsync(CancellationToken token)
        {
            Flushes++;
            if (fault == Fault.Flush) throw new IOException("Stopped flushing a hint");
            if (fault == Fault.Cancel) stop!.Cancel();
            if (fault == Fault.Timeout)
            {
                var expired = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                using var registration = token.Register(() => expired.TrySetResult());
                await expired.Task.WaitAsync(TimeSpan.FromSeconds(5));
            }
        }
    }

    static void Require(bool ok, string reason)
    {
        if (!ok) throw new InvalidDataException(reason);
    }

    static void Outcome(ServerMetrics metrics, ExchangeOutcome expected, int count = 1)
    {
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            Require(metrics[outcome] == (outcome == expected ? count : 0), $"Wrong {outcome} count");
    }

    static async Task Count(int limit, bool expect, int hints)
    {
        using var peer = new Peer(expect ? Expect : First);
        var metrics = new ServerMetrics();
        var settings = new ServerOptions { MaxInterim = limit, Metrics = metrics };
        int calls = 0, callbacks = 0;
        int grants = expect ? 1 : 0;
        HttpResponse Produce() => callbacks == hints ? new HttpResponse(200) : HttpResponse.EarlyHints(Style, _ =>
        {
            Require(peer.Flushes == grants + ++callbacks, "Callback started before flush");
            return ValueTask.FromResult(Produce());
        });
        await HttpServer.ServeConnectionAsync(peer, settings, (_, _) =>
            ValueTask.FromResult(++calls == 1 ? Produce() : new HttpResponse(204)));
        int allowed = limit - grants;
        int sent = Math.Min(hints, allowed);
        string prefix = (expect ? Grant : "") + string.Concat(Enumerable.Repeat(Hint, sent));
        Require(peer.Output.StartsWith(prefix, StringComparison.Ordinal), "Wrong hint order");
        string tail = peer.Output[prefix.Length..];
        Require(callbacks == sent && peer.Flushes == grants + sent, "Wrong number of callbacks");
        if (hints > allowed)
        {
            Require(calls == 1 && tail.StartsWith("HTTP/1.1 500 ") &&
                tail.EndsWith("\r\nConnection: close\r\nContent-Length: 0\r\n\r\n") &&
                tail.Split("HTTP/1.1 ").Length == 2, "Excess hint did not stop the exchange");
            Outcome(metrics, ExchangeOutcome.ApplicationFailed);
        }
        else
        {
            Require(calls == 2 && tail.StartsWith("HTTP/1.1 200 OK") &&
                tail.Contains("\r\n\r\nHTTP/1.1 204 ") && !tail.Contains("Link:"), "Wrong final response");
            Outcome(metrics, ExchangeOutcome.Completed, 2);
        }
    }

    static async Task LegacyCount(int limit)
    {
        using var peer = new Peer(Legacy);
        var options = new ServerOptions { MaxInterim = limit, Metrics = new() };
        int calls = 0, callbacks = 0;
        HttpResponse NextResponse() => callbacks == 2
            ? new HttpResponse(200, "hello"u8.ToArray())
            : HttpResponse.EarlyHints(Style, _ =>
            {
                callbacks++;
                return ValueTask.FromResult(NextResponse());
            });

        await HttpServer.ServeConnectionAsync(peer, options, (_, _) =>
        {
            calls++;
            return ValueTask.FromResult(NextResponse());
        });
        Require(callbacks == limit, "Wrong legacy callback count");
        Require(calls == 1 && peer.Flushes == 0 && !peer.Output.Contains("Link:") &&
            peer.Output.Split("HTTP/1.1 ").Length == 2, "Legacy hint or successor escaped");
        bool complete = limit == 2;
        Require(peer.Output.StartsWith(complete ? "HTTP/1.1 200 OK" : "HTTP/1.1 500 ") &&
            peer.Output.EndsWith(complete ? "\r\n\r\nhello" : "\r\n\r\n"), "Wrong legacy final response");
        Outcome(options.Metrics, complete ? ExchangeOutcome.Completed : ExchangeOutcome.ApplicationFailed);
    }

    static async Task Broken(Fault fault)
    {
        using var stop = new CancellationTokenSource();
        using var peer = new Peer(First, fault, stop);
        var metrics = new ServerMetrics();
        var options = new ServerOptions { Metrics = metrics, WriteTimeout = TimeSpan.FromMilliseconds(250) };
        int callbacks = 0, calls = 0;
        try
        {
            await HttpServer.ServeConnectionAsync(peer, options, (_, _) =>
            {
                calls++;
                return ValueTask.FromResult(HttpResponse.EarlyHints(Style, _ =>
                {
                    callbacks++;
                    return ValueTask.FromResult(new HttpResponse(200));
                }));
            }, stop.Token);
            throw new InvalidDataException("Suppressed a failed hint");
        }
        catch (IOException) when (fault is Fault.Write or Fault.Flush) { }
        catch (OperationCanceledException) when (fault is Fault.Cancel or Fault.Timeout) { }
        Require(calls == 1 && callbacks == 0 && peer.Writes == 1, "Continued after failed transport");
        Require(peer.Output == (fault == Fault.Write ? Hint[..8] : Hint), "Published a second status");
        Outcome(metrics, fault switch
        {
            Fault.Cancel => ExchangeOutcome.Cancelled,
            Fault.Timeout => ExchangeOutcome.ResponseTimeout,
            _ => ExchangeOutcome.TransportFailed
        });
    }

    static async Task Reject(HttpResponse reply, string prefix = "")
    {
        using var peer = new Peer(First);
        var metrics = new ServerMetrics();
        int calls = 0;
        await HttpServer.ServeConnectionAsync(peer, new ServerOptions { Metrics = metrics }, (_, _) =>
        {
            calls++;
            return ValueTask.FromResult(reply);
        });
        Require(calls == 1 && peer.Output.StartsWith(prefix + "HTTP/1.1 500 ") &&
            peer.Output.EndsWith("\r\nConnection: close\r\nContent-Length: 0\r\n\r\n") &&
            peer.Output[prefix.Length..].Split("HTTP/1.1 ").Length == 2, "Invalid hint leaked or reused");
        Outcome(metrics, ExchangeOutcome.ApplicationFailed);
    }

    static async Task Streaming()
    {
        using var peer = new Peer(Post);
        var metrics = new ServerMetrics();
        int calls = 0;
        await HttpServer.ServeConnectionAsync(peer, new ServerOptions { Metrics = metrics },
            async (request, body, token) =>
            {
                calls++;
                if (request.Target == "/next") return new HttpResponse(204);
                await body.DrainAsync();
                var hints = HttpResponse.EarlyHints(Style, _ =>
                {
                    Require(peer.Flushes == 1, "Hints still buffered");
                    return ValueTask.FromResult(HttpResponse.Stream(
                        (output, _) => output.WriteAsync(1, span => { span[0] = (byte)'a'; return 1; })));
                });
                hints.Headers.Add(new("link", Script));
                return hints;
            });
        string prefix = Hint[..^2] + "Link: " + Script + "\r\n\r\n";
        Require(calls == 2 && peer.Output.StartsWith(prefix + "HTTP/1.1 200 OK\r\nDate: ") &&
            peer.Output.Contains("\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n0\r\n\r\nHTTP/1.1 204 ") &&
            !peer.Output[prefix.Length..].Contains("Link:"), "Wrong streamed response or successor");
        Outcome(metrics, ExchangeOutcome.Completed, 2);
    }

    static async Task Abandoned(bool legacy, bool timeout)
    {
        using var peer = new Peer(legacy ? LegacyPost : Post);
        using var stop = new CancellationTokenSource();
        var budget = new RequestBodyBudget(3);
        var clock = new Simulation.ManualClock();
        var options = new ServerOptions
        {
            MaxBodyBytes = 3, BodyBudget = budget, Metrics = new(), TimeProvider = clock,
            WriteTimeout = TimeSpan.FromSeconds(1)
        };
        string prefix = legacy ? "" : Hint;
        var release = new TaskCompletionSource<HttpResponse>(TaskCreationOptions.RunContinuationsAsynchronously);
        var server = HttpServer.ServeConnectionAsync(peer, options, (_, _) =>
            ValueTask.FromResult(HttpResponse.EarlyHints(Style, _ => new(release.Task))), stop.Token);
        Require(peer.Output == prefix && !server.IsCompleted, "Continuation did not suspend");
        if (timeout) clock.Advance(options.WriteTimeout);
        else stop.Cancel();
        try { await server.WaitAsync(TimeSpan.FromSeconds(5)); throw new InvalidDataException("Cancellation lost"); }
        catch (OperationCanceledException) { }
        Require(budget.Available == 0 && peer.Output == prefix, "Retained body released early");
        release.SetResult(new HttpResponse(200));
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        while (budget.Available != 3) await Task.Delay(1, limit.Token);
        Require(peer.Output == prefix, "Late result escaped");
        Outcome(options.Metrics, timeout ? ExchangeOutcome.ResponseTimeout : ExchangeOutcome.Cancelled);
    }

    // Delay timer delivery so the monotonic checks must catch equality.
    static async Task CheckClock()
    {
        var limit = TimeSpan.FromSeconds(5);
        foreach (bool legacy in new[] { false, true })
        foreach (int offset in new[] { -1, 0, 1 })
        {
            var clock = new Simulation.ManualClock { HoldTimers = true };
            string prefix = legacy ? "" : Hint + Hint;
            using var peer = new Peer(legacy ? Legacy : First);
            var metrics = new ServerMetrics();
            var options = new ServerOptions { WriteTimeout = limit, Metrics = metrics, MaxRequests = 1, TimeProvider = clock };
            var hints = HttpResponse.EarlyHints(Style, _ =>
            {
                clock.Advance(limit / 2);
                return ValueTask.FromResult(HttpResponse.EarlyHints(Style, _ =>
                {
                    clock.Advance(limit - clock.Elapsed - TimeSpan.FromTicks(2));
                    return ValueTask.FromResult(HttpResponse.Write(1, bytes =>
                    {
                        // The final status is staged but no final byte was written.
                        clock.Advance(TimeSpan.FromTicks(2 + offset));
                        bytes[0] = (byte)'x';
                        return 1;
                    }));
                }));
            });
            bool expired = false;
            try { await HttpServer.ServeConnectionAsync(peer, options, (_, _) => ValueTask.FromResult(hints)); }
            catch (OperationCanceledException) { expired = true; }
            Require(peer.Flushes == (legacy ? 0 : 2) && peer.Output.StartsWith(prefix), "Missing prior hints");
            Require(expired == (offset >= 0), $"Wrong final deadline at offset {offset}");
            if (expired) Require(peer.Output == prefix, "Final bytes after expiry");
            else Require(peer.Output.EndsWith("\r\n\r\nx"), "Missing timely response");
            Outcome(metrics, expired ? ExchangeOutcome.ResponseTimeout : ExchangeOutcome.Completed);
        }
        Console.WriteLine("One response budget for HTTP/1.1 and HTTP/1.0 at offsets -1, 0, 1.");
    }

    public static async Task Check()
    {
        foreach (int limit in new[] { 1, 3, 16 })
        foreach (bool expect in new[] { false, true })
        {
            int left = limit - (expect ? 1 : 0);
            await Count(limit, expect, left);
            await Count(limit, expect, left + 1);
        }
        foreach (var fault in new[] { Fault.Write, Fault.Flush, Fault.Cancel, Fault.Timeout }) await Broken(fault);
        static HttpResponse Good() => HttpResponse.EarlyHints(Style, _ => ValueTask.FromResult(new HttpResponse(200)));
        await Reject(new HttpResponse(103));
        await Reject(Good() with { StatusCode = 200 });
        await Reject(Good() with { Body = "x"u8.ToArray() });
        var trailers = Good();
        trailers.Trailers.Add(new("X-End", "x"));
        await Reject(trailers);
        foreach (var field in new HttpField[] { new("Content-Length", "0"), new("Connection", "close"),
            new("Link", "x\r\n"), new("Link", new string('x', 8192)), new("Link", " ") })
        {
            var hint = Good();
            hint.Headers.Add(field);
            await Reject(hint);
        }
        var many = Good();
        for (int i = 0; i < 100; i++) many.Headers.Add(new("Link", Script));
        await Reject(many);
        var large = Good();
        for (int i = 0; i < 9; i++) large.Headers.Add(new("Link", new string('a', 8100)));
        await Reject(large);
        await Reject(HttpResponse.EarlyHints(Style, _ => throw new Exception("No final response")), Hint);
        await Streaming();
        await LegacyCount(1);
        await LegacyCount(2);
        foreach (bool legacy in new[] { false, true })
        foreach (bool timeout in new[] { false, true })
            await Abandoned(legacy, timeout);
        await CheckClock();
        Console.WriteLine("Early Hints passed count, invalid metadata, partial write, flush, deadline and ownership checks.");
    }
}
