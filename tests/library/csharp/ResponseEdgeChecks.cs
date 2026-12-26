using System.Text;
using Http11;

namespace Simulation;

// Limits of the response writer at their exact value. Fault injection showed
// that no fast check held them there (#89, evidence/MUTATION.md).
static class ResponseEdgeChecks
{
    const string Get = "GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n";
    const string Upload = "POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 1\r\n\r\na";
    static int cases;

    sealed class Peer(string input) : TestConnection(Encoding.ASCII.GetBytes(input))
    {
        public string Output => Encoding.ASCII.GetString(output.WrittenSpan);
        public Action? Flushing;
        public override Task FlushAsync(CancellationToken token)
        {
            Flushing?.Invoke();
            return Task.CompletedTask;
        }
    }

    static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
        cases++;
    }

    static async Task<string> Reply(string input, Func<HttpResponse> make, ServerOptions? options = null)
    {
        using var peer = new Peer(input);
        await HttpServer.ServeConnectionAsync(peer, options ?? new(), (_, _) => ValueTask.FromResult(make()));
        return peer.Output;
    }

    // RFC 9110 §§15.3.5, 15.3.6 and 15.4.5. A duplex reply always has chunked
    // content, which 204, 205 and 304 cannot carry. The factory refuses those
    // statuses too, but a copy of the record can change the status afterwards.
    static async Task DuplexStatus()
    {
        foreach (var (status, allowed) in new[] { (199, false), (200, true), (203, true), (204, false), (205, false), (206, true),
                                                  (303, true), (304, false), (305, true), (599, true), (600, false) })
        {
            using var peer = new Peer(Upload);
            await HttpServer.ServeConnectionAsync(peer, new ServerOptions(), (_, _, _) => ValueTask.FromResult(
                HttpResponse.Duplex(async (input, _, _) => await input.DrainAsync()) with { StatusCode = status }));
            Require(peer.Output.StartsWith($"HTTP/1.1 {(allowed ? status : 500)} ") &&
                peer.Output.EndsWith("\r\n0\r\n\r\n") == allowed, $"duplex reply with status {status}: {peer.Output}");
        }
    }

    // RFC 9110 §9.3.6. Bytes after a refused CONNECT may be tunnel data, so
    // they are never a request. A 2xx without a tunnel would be a false promise.
    static async Task Connect()
    {
        const string input = "CONNECT x:1 HTTP/1.1\r\nHost: x:1\r\n\r\nGET / HTTP/1.1\r\nHost: x\r\n\r\n";
        var options = new ServerOptions { TunnelAuthority = "x:1" };
        foreach (var (status, expected) in new[] { (299, 500), (300, 300), (405, 405) })
        {
            string output = await Reply(input, () => new HttpResponse(status), options);
            Require(output.StartsWith($"HTTP/1.1 {expected} ") && output.Contains("\r\nConnection: close\r\n") &&
                output.Split("HTTP/1.1 ").Length == 2, $"CONNECT answered with {status}: {output}");
        }
    }

    // spec/SECTIONS.md. A 103 has the same limits as any other head.
    static async Task Hints()
    {
        async Task Try(string name, IReadOnlyList<string> links, bool allowed)
        {
            string output = await Reply(Get, () =>
            {
                var hint = HttpResponse.EarlyHints(links[0], _ => ValueTask.FromResult(new HttpResponse(200)));
                foreach (string link in links.Skip(1)) hint.Headers.Add(new("Link", link));
                return hint;
            });
            Require(output.StartsWith(allowed ? "HTTP/1.1 103 " : "HTTP/1.1 500 ") &&
                output.Split("\r\nLink: ").Length - 1 == (allowed ? links.Count : 0), $"{name}: {output[..Math.Min(80, output.Length)]}");
        }
        foreach (int count in new[] { 100, 101 })
            await Try($"{count} Link fields", Enumerable.Repeat("a", count).ToArray(), count == 100);
        const int section = 65536, overhead = 8;
        int start = "HTTP/1.1 103 Early Hints\r\n\r\n".Length;
        foreach (int extra in new[] { 0, 1 })
        {
            var links = Enumerable.Repeat(new string('a', 8000), 8).ToList();
            links.Add(new string('a', section + extra - start - links.Sum(link => link.Length + overhead) - overhead));
            await Try($"a 103 of {section + extra} bytes", links, extra == 0);
        }
    }

    // RFC 9110 §6.6.2. The declaration names each trailer once.
    static async Task Trailers()
    {
        const string input = "GET / HTTP/1.1\r\nHost: x\r\nTE: trailers\r\nConnection: TE, close\r\n\r\n";
        foreach (var (names, declared) in new (string[], string?)[]
            { (["X-A"], "X-A"), (["X-A", "x-a"], "X-A"), (["X-A", "X-B"], "X-A, X-B"), (["X-A", "X-B", "x-b"], "X-A, X-B"), (["x-"], null) })
        {
            string output = await Reply(input, () =>
            {
                var response = HttpResponse.Text("a");
                foreach (string name in names) response.Trailers.Add(new(name, "1"));
                return response;
            });
            Require(declared == null ? output.StartsWith("HTTP/1.1 500 ") : output.Contains($"\r\nTrailer: {declared}\r\n"),
                $"trailers {string.Join(", ", names)}: {output}");
        }
    }

    static async Task Clocks()
    {
        // No timer fires in the first runs, as when the machine is busy. Only the
        // clock checks can see that the time is up.
        TimeSpan body = TimeSpan.FromSeconds(10), write = TimeSpan.FromSeconds(8), used = TimeSpan.FromSeconds(5);
        foreach (bool late in new[] { false, true })
        {
            // A duplex reply starts five seconds into the upload budget. The
            // upload deadline is nearer than the write limit and must win (#101).
            var clock = new ManualClock { HoldTimers = true };
            var options = new ServerOptions { TimeProvider = clock, BodyTimeout = body, HandlerTimeout = body, WriteTimeout = write };
            using var peer = new Peer(Upload);
            var serving = HttpServer.ServeConnectionAsync(peer, options, (_, _, _) =>
            {
                clock.Advance(used);
                return ValueTask.FromResult(HttpResponse.Duplex(async (input, output, _) =>
                {
                    await input.DrainAsync();
                    clock.Advance(body - used - TimeSpan.FromTicks(late ? 0 : 1));
                    await output.WriteAsync("b"u8.ToArray());
                }));
            });
            await Finish(serving, late);
            Require(peer.Output.EndsWith("1\r\nb\r\n0\r\n\r\n") != late && peer.Output.Contains("1\r\nb\r\n") != late,
                $"duplex write {(late ? "at" : "before")} the upload deadline: {peer.Output}");

            // The handler has the whole body but answers when its time is up.
            clock = new ManualClock { HoldTimers = true };
            options = new ServerOptions { TimeProvider = clock, BodyTimeout = body, HandlerTimeout = body, WriteTimeout = write };
            using var other = new Peer(Upload);
            serving = HttpServer.ServeConnectionAsync(other, options, async (_, input, _) =>
            {
                await input.DrainAsync();
                clock.Advance(body - TimeSpan.FromTicks(late ? 0 : 1));
                return new HttpResponse(200);
            });
            await Finish(serving, late);
            Require(other.Output.StartsWith("HTTP/1.1 200 ") != late && other.Output == "" == late,
                $"reply {(late ? "at" : "before")} the handler deadline: {other.Output}");
        }

        // The time runs out inside a flush. Application code must not run after it.
        // The last flush comes after every byte of the reply, so there the
        // connection reports a late reply instead of serving another request.
        foreach (int slow in new[] { 0, 1, 2 })
        {
            var clock = new ManualClock { HoldTimers = true };
            var options = new ServerOptions { TimeProvider = clock, WriteTimeout = write };
            using var peer = new Peer(Upload);
            int flushes = 0, calls = 0;
            peer.Flushing = () => { if (++flushes == slow) clock.Advance(write); };
            bool finished = true;
            try
            {
                await HttpServer.ServeConnectionAsync(peer, options, (_, _, _) => ValueTask.FromResult(
                    HttpResponse.Duplex(async (input, _, _) => { calls++; await input.DrainAsync(); })));
            }
            catch (OperationCanceledException) { finished = false; }
            Require(calls == (slow == 1 ? 0 : 1) && finished == (slow == 0), $"duplex flush {slow} past the deadline: {calls} calls, finished {finished}");

            if (slow == 2) continue;
            clock = new ManualClock { HoldTimers = true };
            options = new ServerOptions { TimeProvider = clock, WriteTimeout = write };
            using var hinted = new Peer(Get);
            hinted.Flushing = () => clock.Advance(slow == 1 ? write : TimeSpan.Zero);
            calls = 0;
            await Finish(HttpServer.ServeConnectionAsync(hinted, options, (_, _) => ValueTask.FromResult(
                HttpResponse.EarlyHints("a", _ => { calls++; return ValueTask.FromResult(new HttpResponse(200)); }))), slow == 1);
            Require(calls == 1 - slow, $"flush of a 103 {(slow == 1 ? "past" : "before")} the deadline: {calls} calls");
        }

        // The timers run here. A borrowed handler is synchronous, so its limit
        // can only withhold the reply once it returns.
        foreach (bool late in new[] { false, true })
        {
            var clock = new ManualClock();
            var plan = new EndpointPlan(new() { TimeProvider = clock, HandlerTimeout = used, WriteTimeout = body },
            [
                Endpoint.Borrowed("GET", "/", EndpointField.None, _ =>
                {
                    clock.Advance(used - TimeSpan.FromTicks(late ? 0 : 1));
                    return new HttpResponse(200);
                })
            ]);
            using var peer = new Peer(Get);
            await Finish(plan.ServeConnectionAsync(peer), late);
            Require(peer.Output.StartsWith("HTTP/1.1 200 ") != late && peer.Output == "" == late,
                $"borrowed handler {(late ? "at" : "before")} its deadline: {peer.Output}");
        }

        static async Task Finish(Task serving, bool late)
        {
            try { await serving; }
            catch (OperationCanceledException) when (late) { }
        }
    }

    public static async Task Check()
    {
        await DuplexStatus();
        await Connect();
        await Hints();
        await Trailers();
        await Clocks();
        Console.WriteLine($"{cases} response edges passed: duplex statuses, refused CONNECT, hint limits, trailer names and deadlines.");
    }
}
