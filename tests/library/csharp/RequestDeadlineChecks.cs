#nullable enable
using Http11;
using System.Text;

static class RequestDeadlineChecks
{
    const string Head = "POST /first HTTP/1.1\r\nHost: test\r\n";
    const string Chunked = Head + "Transfer-Encoding: chunked\r\n\r\n3\r\n";
    const string Last = "\r\n0\r\nX-End: yes\r\n\r\n";
    const string Next = "GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";

    // The second read owns its destination until released. Return normal bytes
    // even after cancellation, including a complete pipelined successor.
    sealed class Peer(string prefix, string suffix, bool inline = false) : TestConnection(Encoding.ASCII.GetBytes(prefix))
    {
        public readonly TaskCompletionSource Pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource<Task> Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public int Reads, Writes;
        public bool CancelledAtCompletion, RetiredBeforeReturn;
        public string Output => Encoding.ASCII.GetString(output.WrittenSpan);

        public override async ValueTask<int> ReadAsync(Memory<byte> bytes, CancellationToken token = default)
        {
            if (++Reads == 1) return Read(bytes.Span);
            if (Reads != 2) throw new InvalidDataException("Unexpected transport read");
            if (inline) return Encoding.ASCII.GetBytes(suffix + Next, bytes.Span);
            Pending.SetResult();
            var server = await Release.Task;
            int count = Encoding.ASCII.GetBytes(suffix + Next, bytes.Span);
            // Observe ownership at the end of the pending read, including
            // work scheduled asynchronously by the cancellation callback.
            RetiredBeforeReturn = server.IsCompleted;
            CancelledAtCompletion = token.IsCancellationRequested;
            return count;
        }

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
        {
            Writes++;
            return base.WriteAsync(data, CancellationToken.None);
        }
    }

    static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidDataException(message);
    }

    // The clock probe substitutes a tick source in a temporary build. The
    // base fixture still exercises real cancellation on the original binary.
    enum Budget { Signal, Body, Handler, Tie }
    const string Clock = "Http11.RequestClock";

    static async Task Run(string cut, bool pull, bool cancel, Budget budget = Budget.Signal, int offset = 0)
    {
        using var peer = cut switch
        {
            "fixed" => new Peer(Head + "Content-Length: 3\r\n\r\n", "abc"),
            "chunk" => new Peer(Chunked, "abc" + Last),
            "trailers" => new Peer(Chunked + "abc" + Last[..^1], Last[^1..]),
            _ => throw new ArgumentException(nameof(cut))
        };
        using var stop = new CancellationTokenSource();
        const long origin = 127;
        bool clock = budget != Budget.Signal;
        var calls = new List<string>();
        Task<HttpResponse>? application = null;
        byte[] destination = "????"u8.ToArray();

        void CheckTrailers(IReadOnlyList<HttpField> fields) =>
            Require(cut == "fixed" ? fields.Count == 0 : fields is [{ Name: "x-end", Value: "yes" }],
                "Wrong trailers");

        ValueTask<HttpResponse> Buffered(HttpRequest request, CancellationToken token)
        {
            calls.Add(request.Target);
            if (request.Target == "/next") return ValueTask.FromResult(new HttpResponse(204));
            Require(request.Body.Span.SequenceEqual("abc"u8), "Wrong buffered body");
            CheckTrailers(request.Trailers);
            return ValueTask.FromResult(new HttpResponse(200));
        }

        ValueTask<HttpResponse> Pull(HttpRequest request, HttpRequestBody body, CancellationToken token)
        {
            calls.Add(request.Target);
            if (request.Target == "/next") return ValueTask.FromResult(new HttpResponse(204));
            application = Consume(body, token);
            return new(application);
        }

        async Task<HttpResponse> Consume(HttpRequestBody body, CancellationToken token)
        {
            try
            {
                Require(await body.ReadAsync(destination) == 3, "Wrong byte count");
                Require(destination.AsSpan().SequenceEqual("abc?"u8), "Wrong streamed body");
                Require(!cancel || cut == "trailers", "Published late body bytes");
                if (clock && cut == "trailers")
                    AppContext.SetData(Clock, origin + TimeSpan.TicksPerSecond);
                if (cut != "fixed") await body.DrainAsync();
                Require(!cancel, "Published late trailer completion");
                Require(body.IsComplete && await body.ReadAsync(destination) == 0, "Missing verified end");
                CheckTrailers(body.Trailers);
            }
            catch (OperationCanceledException) when (cancel && token.IsCancellationRequested)
            {
                Require(!body.IsComplete, "Cancelled read published the message end");
                try { _ = body.Trailers; throw new InvalidDataException("Published late trailers"); }
                catch (InvalidOperationException) { }
                try { await body.DrainAsync(); throw new Exception("Retry succeeded"); }
                catch (Exception e) when (e is IOException or ObjectDisposedException) { }
            }
            // A handler that catches cancellation cannot authorize success.
            return new HttpResponse(200);
        }

        var metrics = new ServerMetrics();
        var shorter = TimeSpan.FromSeconds(3);
        var longer = TimeSpan.FromSeconds(7);
        var options = new ServerOptions
        {
            Metrics = metrics,
            BodyTimeout = budget == Budget.Handler ? longer : shorter,
            HandlerTimeout = budget == Budget.Body ? longer : shorter
        };
        // A buffered handler's own timeout starts only after the upload.
        long limit = !pull && budget == Budget.Handler ? longer.Ticks : shorter.Ticks;
        if (clock) AppContext.SetData(Clock, origin);
        var server = pull ? HttpServer.ServeConnectionAsync(peer, options, Pull, stop.Token)
                          : HttpServer.ServeConnectionAsync(peer, options, Buffered, stop.Token);
        await Task.WhenAny(peer.Pending.Task, server);
        Require(peer.Pending.Task.IsCompleted && !server.IsCompleted, "Missing pending read");
        var expected = (byte[])destination.Clone();
        if (clock) AppContext.SetData(Clock, origin + limit + offset);
        else if (cancel) stop.Cancel();
        peer.Release.SetResult(server);
        try { await server; Require(!cancel, "Connection ignored cancellation"); }
        catch (OperationCanceledException) when (cancel) { }
        // The connection can retire before a cancelled handler finishes.
        if (application != null) await application;
        Require(!peer.RetiredBeforeReturn, "Connection retired with a read outstanding");
        Require(peer.Reads == 2, "Additional transport read");
        Require(peer.CancelledAtCompletion == (cancel && !clock), "Wrong transport cancellation state");
        if (cancel)
        {
            Require(destination.AsSpan().SequenceEqual(expected), "Changed destination after cancellation");
            Require(pull ? calls is ["/first"] : calls.Count == 0, "Unexpected handler dispatch");
            Require(peer.Writes == 0, "Wrote a response after cancellation");
        }
        else
        {
            Require(calls is ["/first", "/next"], "Wrong application order");
            var replies = peer.Output.Split("HTTP/1.1 ");
            Require(replies.Length == 3 && replies[0] == "" &&
                replies[1].StartsWith("200 OK\r\nDate: ") && replies[1].EndsWith("\r\nContent-Length: 0\r\n\r\n") &&
                replies[2].StartsWith("204 ") && replies[2].EndsWith("\r\nConnection: close\r\n\r\n"),
                "Wrong response or successor");
        }
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
        {
            var cause = budget switch
            {
                Budget.Signal => ExchangeOutcome.Cancelled,
                Budget.Handler when pull => ExchangeOutcome.HandlerTimeout,
                _ => ExchangeOutcome.BodyTimeout
            };
            int wanted = cancel ? (outcome == cause ? 1 : 0)
                                : (outcome == ExchangeOutcome.Completed ? 2 : 0);
            Require(metrics[outcome] == wanted, $"Expected {wanted} {outcome}, got {metrics[outcome]}");
        }
    }

    // Give the application one byte before moving the clock. In one case
    // the next pull can finish inline from read-ahead. In the other, even
    // starting the second transport read at expiry would be a mistake.
    static async Task Entry(bool ready, Budget budget, int offset)
    {
        const string prefix = Head + "Content-Length: 3\r\n\r\na";
        using var peer = new Peer(ready ? prefix + "bc" + Next : prefix, "bc", inline: true);
        var metrics = new ServerMetrics();
        var options = new ServerOptions
        {
            Metrics = metrics,
            BodyTimeout = TimeSpan.FromSeconds(budget == Budget.Handler ? 7 : 3),
            HandlerTimeout = TimeSpan.FromSeconds(budget == Budget.Body ? 7 : 3)
        };
        var calls = new List<string>();
        byte[] dst = "????"u8.ToArray();
        bool stopped = false, completed = false, cancelled = false;
        const long origin = 127;
        AppContext.SetData(Clock, origin);

        async ValueTask<HttpResponse> Pull(HttpRequest request, HttpRequestBody body, CancellationToken token)
        {
            calls.Add(request.Target);
            if (request.Target == "/next") return new HttpResponse(204);
            Require(await body.ReadAsync(dst.AsMemory(0, 1)) == 1 && dst[0] == 'a', "Missing first byte");
            AppContext.SetData(Clock, origin + 3 * TimeSpan.TicksPerSecond + offset);
            try
            {
                Require(await body.ReadAsync(dst.AsMemory(1)) == 2, "Wrong remaining count");
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { stopped = true; }
            completed = body.IsComplete;
            return new HttpResponse(200);
        }

        try { await HttpServer.ServeConnectionAsync(peer, options, Pull); }
        catch (OperationCanceledException) { cancelled = true; }
        if (offset >= 0)
        {
            Require(peer.Reads == 1, "Started expired transport read");
            Require(dst.AsSpan().SequenceEqual("a???"u8), "Published expired buffered bytes");
            Require(stopped && cancelled && !completed, "Missing expiry at pull");
            Require(calls is ["/first"] && peer.Writes == 0, "Reused expired connection");
            var cause = budget == Budget.Handler ? ExchangeOutcome.HandlerTimeout : ExchangeOutcome.BodyTimeout;
            Require(metrics[cause] == 1, "Wrong timeout cause");
        }
        else
        {
            Require(peer.Reads == (ready ? 1 : 2), "Wrong refill count");
            Require(!stopped && !cancelled && completed && dst.AsSpan().SequenceEqual("abc?"u8), "Lost timely data");
            Require(calls is ["/first", "/next"] && metrics[ExchangeOutcome.Completed] == 2,
                "Missing successor");
            var replies = peer.Output.Split("HTTP/1.1 ");
            Require(replies.Length == 3 && replies[1].StartsWith("200 OK\r\n") && replies[2].StartsWith("204 "),
                "Wrong response order");
        }
    }

    public static async Task CheckEntry()
    {
        var failures = new List<string>();
        int count = 0;
        foreach (bool ready in new[] { false, true })
        foreach (var budget in new[] { Budget.Body, Budget.Handler, Budget.Tie })
        foreach (int offset in new[] { -1, 0, 1 })
        {
            try { await Entry(ready, budget, offset).WaitAsync(TimeSpan.FromSeconds(10)); }
            catch (Exception e) { failures.Add($"ready={ready} budget={budget} offset={offset} {e.Message}"); }
            count++;
        }
        if (failures.Count != 0) throw new InvalidDataException(string.Join(Environment.NewLine, failures));
        Console.WriteLine($"{count} pull entry schedules passed");
    }

    public static async Task CheckClock()
    {
        var failures = new List<string>();
        int count = 0;
        foreach (var cut in new[] { "fixed", "chunk", "trailers" })
        foreach (var (pull, budget) in new[] { (false, Budget.Body), (false, Budget.Handler),
            (true, Budget.Body), (true, Budget.Handler), (true, Budget.Tie) })
        foreach (int offset in new[] { -1, 0, 1 })
        {
            try { await Run(cut, pull, offset >= 0, budget, offset).WaitAsync(TimeSpan.FromSeconds(10)); }
            catch (Exception e) { failures.Add($"{cut} pull={pull} budget={budget} offset={offset} {e.Message}"); }
            count++;
        }
        if (failures.Count != 0) throw new InvalidDataException(string.Join(Environment.NewLine, failures));
        Console.WriteLine($"{count} request clock schedules passed");
    }

    public static async Task Check()
    {
        var failures = new List<string>();
        int count = 0;
        foreach (var cut in new[] { "fixed", "chunk", "trailers" })
        foreach (bool pull in new[] { false, true })
        foreach (bool cancel in new[] { false, true })
        {
            try { await Run(cut, pull, cancel).WaitAsync(TimeSpan.FromSeconds(10)); }
            catch (Exception e) { failures.Add($"{cut} pull={pull} cancel={cancel} {e.Message}"); }
            count++;
        }
        if (failures.Count != 0) throw new InvalidDataException(string.Join(Environment.NewLine, failures));
        Console.WriteLine($"{count} request read completion and cancellation schedules passed");
    }
}
