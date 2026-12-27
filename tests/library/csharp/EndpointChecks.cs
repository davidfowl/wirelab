using Http11;
using System.Text;

sealed class EndpointChecks(string input, int width = 8192) : TestConnection(Encoding.ASCII.GetBytes(input), width)
{
    const string Host = " HTTP/1.1\r\nHost: a.test\r\n";
    const string Expect = "Expect: 100-continue\r\n";
    const string Chunks = "Transfer-Encoding: chunked\r\n\r\n";
    const string One = "Content-Length: 1\r\n\r\na";
    const string Ping = "GET /" + Host + "\r\n";
    static readonly HeaderProjection None = HeaderProjection.None;
    static ValueTask<HttpResponse> Empty(ProjectedRequest request, CancellationToken token) => new(new HttpResponse(204));

    static void Invalid(Action action)
    {
        try { action(); }
        catch (ArgumentException) { return; }
        throw new InvalidDataException("Invalid endpoint registration accepted");
    }

    public static async Task Check()
    {
        var ping = Endpoint.Buffered("GET", "/", None, Empty);
        Invalid(() => new EndpointPlan(new(), [ping, ping]));
        Invalid(() => new EndpointPlan(new(), [ping], maxConcurrentRequests: 0));
        Invalid(() => Endpoint.Buffered("NOT VALID", "/", None, Empty));
        Invalid(() => Endpoint.Buffered("CONNECT", "/", None, Empty));
        Invalid(() => Endpoint.Buffered("GET", "/?query", None, Empty));
        Invalid(() => Endpoint.Buffered("GET", "/", None.ForPath("/", None), Empty));
        Invalid(() => Endpoint.Buffered("GET", "/", None, Empty, maxBodyBytes: -1));
        Invalid(() => Endpoint.Buffered("GET", "/", None, Empty, maxConcurrentRequests: 0));
        Invalid(() => EndpointField.Required("not a field"));
        Invalid(() => Endpoint.Borrowed("GET", "/", EndpointField.None, null));
        Invalid(() => Endpoint.Borrowed("GET", "/", null, req => req.Echo()));
        foreach (int width in new[] { 1, 8192 })
        {
            await RootTarget(width);
            await Mixed(width);
            await Specialized(width);
            await ProjectedLength(width);
        }
        await BorrowedWrite();
        await FixedWrite(cancel: false);
        await FixedWrite(cancel: true);
        await Admission();
        await Cancellation(streaming: false);
        await Cancellation(streaming: true);
        Console.WriteLine("Endpoint dispatch, body limits, shared admission, output lifetime and cancellation passed.");
    }

    static async Task RootTarget(int width)
    {
        var targets = new List<string>();
        var plan = new EndpointPlan(new(), [
            Endpoint.Borrowed("GET", "/", EndpointField.None, request =>
            {
                targets.Add(request.Target);
                return new HttpResponse(204);
            })
        ]);
        using var peer = new EndpointChecks(Ping + "GET /?q=1" + Host + "\r\n" +
            "GET http://a.test/" + Host + "\r\n" + Ping, width);
        await plan.ServeConnectionAsync(peer);
        peer.ExpectStatuses(204, 204, 204, 204);
        if (!targets.SequenceEqual(["/", "/?q=1", "http://a.test/", "/"]) ||
            !ReferenceEquals(targets[0], targets[3]))
            throw new InvalidDataException("Root target reuse changed or obscured the original request target");
    }

    void ExpectStatuses(params int[] expected)
    {
        string wire = Encoding.ASCII.GetString(output.WrittenSpan);
        var actual = wire.Split("\r\n").Where(s => s.StartsWith("HTTP/1.1 ")).Select(s => int.Parse(s[9..12]));
        if (!actual.SequenceEqual(expected)) throw new InvalidDataException($"Expected {string.Join(',', expected)}, got {wire}");
        if (expected.Last() >= 400 && !wire.Contains("Connection: close\r\n"))
            throw new InvalidDataException("Rejected request left connection reusable");
    }

    static async Task Send(EndpointPlan plan, string input, params int[] statuses)
    {
        using var peer = new EndpointChecks(input);
        await plan.ServeConnectionAsync(peer);
        peer.ExpectStatuses(statuses);
    }

    static async Task Mixed(int width)
    {
        var budget = new RequestBodyBudget(4);
        int buffered = 0;
        var plan = new EndpointPlan(new() { MaxBodyBytes = 4, BodyBudget = budget }, [
            Endpoint.Buffered("GET", "/", None, Empty, maxBodyBytes: 0),
            Endpoint.Buffered("POST", "/", HeaderProjection.Select("X-A", "Host"), (req, _) =>
            {
                buffered++;
                if (!req.Body.Span.SequenceEqual("ab"u8) || req.Authority != "b.test" ||
                    !req.SelectedHeaders.SequenceEqual([new HttpField("host", "b.test"), new("x-a", "a"), new("x-a", "b")]) ||
                    !req.Trailers.SequenceEqual([new HttpField("x-note", "end")]) || budget.Available != 1)
                    throw new InvalidDataException("Incorrect buffered endpoint or charge");
                return new(new HttpResponse(201));
            }, maxBodyBytes: 3),
            Endpoint.Streaming("PUT", "/", HeaderProjection.Select("X-B"), async (req, body, _) =>
            {
                if (!req.SelectedHeaders.SequenceEqual([new HttpField("x-b", "b")]) || budget.Available != 4)
                    throw new InvalidDataException("Incorrect streaming endpoint or charge");
                await body.DrainAsync();
                return new HttpResponse(202);
            }, maxBodyBytes: 2),
            Endpoint.Buffered("POST", "/large", None, Empty, maxBodyBytes: 5)
        ]);
        const string fields = "X-A: a\r\nX-B: b\r\nx-a: b\r\n";
        // The previous cap (zero) and the remainder of the POST allowance
        // (one byte) are too small for their respective successors.
        using var peer = new EndpointChecks(Ping +
            "POST http://b.test/?q" + Host + fields + Expect + Chunks + "2\r\nab\r\n0\r\nX-Note: end\r\n\r\n" +
            "PUT /" + Host + fields + "Content-Length: 2\r\n\r\nab" + "get /" + Host + "\r\n" + Ping, width);
        await plan.ServeConnectionAsync(peer);
        peer.ExpectStatuses(204, 100, 201, 202, 404, 204);
        await Send(plan, "GET /" + Host + Expect + One, 413);
        await Send(plan, "POST /" + Host + Expect + "Content-Length: 4\r\n\r\n", 413);
        await Send(plan, "POST /large" + Host + Expect + "Content-Length: 5\r\n\r\n", 413);
        await Send(plan, "POST /" + Host + Chunks + "2\r\nab\r\n2\r\ncd\r\n0\r\n\r\n" + Ping, 413);
        await Send(plan, "PUT /" + Host + fields + Chunks + "1\r\na\r\n2\r\nbc\r\n0\r\n\r\n" + Ping, 413);
        await Send(plan, "POST /missing" + Host + Expect + One, 404);
        await Send(plan, "POST /missing" + Host + "Content-Length: x\r\n\r\n", 400);
        if (buffered != 1 || budget.Available != 4) throw new InvalidDataException("Dispatch or refund after refusal");
    }

    static async Task ProjectedLength(int width)
    {
        // RFC 9110 §8.6 and tests/library/framing_edges.py. Visibility of
        // the field must not affect body boundaries or the decision to invite.
        foreach (bool selected in new[] { false, true })
        {
            var field = selected ? EndpointField.Required("Content-Length") : EndpointField.None;
            string spelling = "", body = "";
            var plan = new EndpointPlan(new(), [
                Endpoint.Borrowed("POST", "/", field, req =>
                {
                    if (req.SingleValue != (selected ? spelling : null) || !req.Body.SequenceEqual(Encoding.ASCII.GetBytes(body)))
                        throw new InvalidDataException("Changed projected length or body");
                    return new HttpResponse(204);
                }, maxBodyBytes: 5),
                Endpoint.Buffered("GET", "/", None, Empty)
            ]);
            const string head = "POST /" + Host + Expect + "cOnTeNt-LeNgTh: ";
            foreach (string digits in new[] { "05", "00000005", "000000005", new string('0', 1024) + "5", new string('0', 1024) })
            {
                spelling = digits;
                body = digits.EndsWith('5') ? "abcde" : "";
                using var peer = new EndpointChecks(head + "\t" + digits + " \t\r\n\r\n" + body + Ping, width);
                await plan.ServeConnectionAsync(peer);
                if (body.Length == 0) peer.ExpectStatuses(204, 204);
                else peer.ExpectStatuses(100, 204, 204);
            }
            async Task Refuse(string digits, int status)
            {
                using var peer = new EndpointChecks(head + digits + "\r\n\r\n", width);
                await plan.ServeConnectionAsync(peer);
                peer.ExpectStatuses(status);
            }
            await Refuse("", 400);
            await Refuse("5\r\nContent-Length: 05", 400);
            await Refuse("1 0", 400);
            await Refuse("16777217", 413);
            await Refuse("100000000", 413);
            await Refuse("18446744073709551616x", 400);
        }
    }

    static async Task Specialized(int width)
    {
        var budget = new RequestBodyBudget(4);
        int calls = 0;
        var plan = new EndpointPlan(new() { BodyBudget = budget, MaxBodyBytes = 4 }, [
            Endpoint.FixedText("HEAD", "/", "hé", maxBodyBytes: 0),
            Endpoint.FixedText("GET", "/", "hé", maxBodyBytes: 0),
            Endpoint.Borrowed("POST", "/single", EndpointField.Required("X-A"), req =>
            {
                calls++;
                if (req.SingleValue != "" || !req.TryGetRawQuery(out var query) ||
                    !query.SequenceEqual("a=%2F?b") || !req.Body.SequenceEqual("abc"u8) ||
                    req.Trailers is not [{ Name: "x-a", Value: "tail" }] || budget.Available != 0)
                    throw new InvalidDataException("Expected distinct initial and trailing fields");
                return req.Echo(new HttpField("X-Checked", "yes"));
            }),
            Endpoint.Borrowed("GET", "/optional", EndpointField.Optional("X-A"), req =>
            {
                if (req.SingleValue != null || !req.TryGetRawQuery(out var query) || !query.IsEmpty)
                    throw new InvalidDataException("Absent field or empty query");
                return new HttpResponse(204);
            }),
            Endpoint.Borrowed("GET", "/many", EndpointField.Many("X-A"), req =>
            {
                if (req.SelectedHeaders is not [{ Value: "one" }, { Value: "two" }] ||
                    req.TryGetRawQuery(out _)) throw new InvalidDataException("Repeated fields or absent query");
                try { _ = req.SingleValue; }
                catch (InvalidOperationException) { return new HttpResponse(204); }
                throw new InvalidDataException("Ambiguous single value");
            }),
            Endpoint.Borrowed("GET", "/host", EndpointField.Required("Host"), req =>
                new HttpResponse(req.SingleValue == "b.test" && req.Authority == "b.test" ? 204 : 500))
        ], maxConcurrentRequests: 1);
        const string single = "POST /single" + Host + Expect;
        const string two = "X-A: one\r\nx-a: two\r\n";
        await Send(plan, single + One, 400);
        await Send(plan, single + two + One, 400);
        await Send(plan, "GET /optional" + Host + Expect + two + One, 400);
        if (calls != 0 || budget.Available != 4) throw new InvalidDataException("Cardinality failure called handler");

        using var peer = new EndpointChecks("GET /optional?" + Host + "\r\n" +
            "GET /many" + Host + two + "\r\n" + "GET http://b.test/host" + Host + "\r\n" +
            "POST /single?a=%2F?b" + Host + "X-A:\r\n" + Chunks + "3\r\nabc\r\n0\r\nX-A: tail\r\n\r\n", width);
        await plan.ServeConnectionAsync(peer);
        peer.ExpectStatuses(204, 204, 204, 200);
        string echo = Encoding.ASCII.GetString(peer.output.WrittenSpan);
        if (!echo.Contains("X-Checked: yes\r\n") || !echo.EndsWith("\r\n\r\nabc") || calls != 1 || budget.Available != 4)
            throw new InvalidDataException("Borrowed content, header or refund");

        using var fixedReply = new EndpointChecks("HEAD /" + Host + "\r\nGET /" + Host + "Connection: close\r\n\r\n", width);
        await plan.ServeConnectionAsync(fixedReply);
        string text = Encoding.UTF8.GetString(fixedReply.output.WrittenSpan);
        if (!text.Contains("Content-Length: 3\r\n\r\nHTTP/1.1 200 OK\r\n") ||
            !text.EndsWith("Content-Length: 3\r\n\r\nhé") || !text.Contains("Connection: close\r\n") ||
            text.Split("Date: ").Length != 3 || text.Split("Content-Type: text/plain; charset=utf-8\r\n").Length != 3)
            throw new InvalidDataException("Prepared representation changed framing");
    }

    // Hold the transport after handler return. Neither slots nor bytes may
    // become available to another request before this write completes.
    readonly TaskCompletionSource writing = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly TaskCompletionSource resume = new(TaskCreationOptions.RunContinuationsAsynchronously);
    bool pause;
    const int FixedSize = 8140;
    int bodyOffset, reads;
    ReadOnlyMemory<byte> firstBody;
    bool heldInput;

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        if (bodyOffset != 0 && reads++ == 0) firstBody = buffer.Slice(bodyOffset, FixedSize);
        return base.ReadAsync(buffer, token);
    }

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
    {
        if (bodyOffset != 0 && bytes.Length == FixedSize)
        {
            bool sameSlice = bytes.Equals(firstBody);
            firstBody = default;
            writing.SetResult();
            // The transport can still use its slice after cancellation.
            await resume.Task;
            heldInput = sameSlice && !bytes.Span.ContainsAnyExcept((byte)'z');
        }
        else if (pause)
        {
            writing.TrySetResult();
            await resume.Task.WaitAsync(token);
        }
        await base.WriteAsync(bytes, token);
    }

    // One full chunk fills a rented block and exceeds the space left
    // after the head. The separate write must finish before the refund.
    static async Task BorrowedWrite()
    {
        var budget = new RequestBodyBudget(8192);
        var plan = new EndpointPlan(new() { BodyBudget = budget, MaxBodyBytes = 8192 }, [
            Endpoint.Borrowed("POST", "/echo", EndpointField.None, req => req.Echo())
        ], maxConcurrentRequests: 1);
        const string post = "POST /echo" + Host;
        string payload = new('z', 8192);
        using var peer = new EndpointChecks(post + Chunks + "2000\r\n" + payload + "\r\n0\r\n\r\n") { pause = true };
        var active = plan.ServeConnectionAsync(peer);
        await peer.writing.Task.WaitAsync(TimeSpan.FromSeconds(5));
        if (budget.Available != 0) throw new InvalidDataException("Borrowed bytes refunded during write");
        await Send(plan, post + Expect + One, 503);
        peer.resume.SetResult();
        await active;
        if (budget.Available != 8192 || !Encoding.ASCII.GetString(peer.output.WrittenSpan).EndsWith("\r\n\r\n" + payload))
            throw new InvalidDataException("Borrowed bytes did not survive the write");
    }

    // The first 8 KiB read includes the whole body and "PO" of the next POST.
    // The response head leaves too little space to combine the echo with it.
    static async Task FixedWrite(bool cancel)
    {
        const string post = "POST / HTTP/1.1\r\nHost: a\r\n";
        string head = post + $"Content-Length: {FixedSize}\r\n\r\n";
        var budget = new RequestBodyBudget(FixedSize);
        int calls = 0;
        var plan = new EndpointPlan(new() { MaxBodyBytes = FixedSize, BodyBudget = budget, MaxRequests = 2 }, [
            Endpoint.Borrowed("POST", "/", EndpointField.None, req => { calls++; return req.Echo(); })
        ]);
        using var peer = new EndpointChecks(head + new string('z', FixedSize) + post + One) { bodyOffset = head.Length };
        using var stop = new CancellationTokenSource();
        var active = plan.ServeConnectionAsync(peer, stop.Token);
        await peer.writing.Task.WaitAsync(TimeSpan.FromSeconds(5));
        if (cancel) stop.Cancel();
        if (active.IsCompleted || peer.reads != 1 || calls != 1 || budget.Available != 0)
            throw new InvalidDataException("Premature refill, dispatch or body refund");
        peer.resume.SetResult();
        try
        {
            await active.WaitAsync(TimeSpan.FromSeconds(5));
            if (cancel) throw new InvalidDataException("Fixed echo suppressed cancellation");
        }
        catch (OperationCanceledException) when (cancel) { }
        if (!peer.heldInput) throw new InvalidDataException("Fixed echo did not retain the exact input slice");
        if (budget.Available != FixedSize || peer.reads != (cancel ? 1 : 2) || calls != peer.reads ||
            (!cancel && !peer.output.WrittenSpan.EndsWith("\r\n\r\na"u8)))
            throw new InvalidDataException("Fixed body refund or successor");
    }

    static async Task Admission()
    {
        var budget = new RequestBodyBudget(4);
        var plan = new EndpointPlan(new() { MaxBodyBytes = 4, BodyBudget = budget }, [
            Endpoint.Buffered("POST", "/hold", None, Empty, maxBodyBytes: 3, maxConcurrentRequests: 1),
            Endpoint.Buffered("POST", "/other", None, Empty, maxConcurrentRequests: 1),
            Endpoint.Streaming("PUT", "/", None, async (_, body, _) =>
            {
                await body.DrainAsync();
                return new HttpResponse(204);
            }, maxConcurrentRequests: 1),
            Endpoint.Buffered("GET", "/", None, Empty)
        ], maxConcurrentRequests: 2);
        const string hold = "POST /hold" + Host;
        const string other = "POST /other" + Host + Expect;
        using var first = new EndpointChecks(hold + Chunks + "1\r\na\r\n0\r\n\r\n") { pause = true };
        var a = plan.ServeConnectionAsync(first);
        await first.writing.Task.WaitAsync(TimeSpan.FromSeconds(5));
        if (budget.Available != 1) throw new InvalidDataException("Short chunked charge refunded before output");
        await Send(plan, hold + Expect + One, 503); // Endpoint full.
        await Send(plan, other + "Content-Length: 2\r\n\r\n", 503); // Byte budget full.
        await Send(plan, other + One, 100, 204); // Both slots refunded.
        using var second = new EndpointChecks("PUT /" + Host + "Content-Length: 4\r\n\r\nabcd") { pause = true };
        var b = plan.ServeConnectionAsync(second);
        await second.writing.Task.WaitAsync(TimeSpan.FromSeconds(5));
        await Send(plan, Ping, 503); // Global request limit.
        first.resume.SetResult();
        await a;
        first.ExpectStatuses(204);
        await Send(plan, Ping, 204);
        await Send(plan, "PUT /" + Host + Expect + One, 503);
        second.resume.SetResult();
        await b;
        second.ExpectStatuses(204);
        await Send(plan, hold + Expect + One, 100, 204);
        if (budget.Available != 4) throw new InvalidDataException("Missing or duplicate refund");
    }

    static async Task Cancellation(bool streaming)
    {
        var finish = new TaskCompletionSource<HttpResponse>();
        var endpoint = streaming
            ? Endpoint.Streaming("GET", "/", None, (_, _, _) => new(finish.Task))
            : Endpoint.Buffered("GET", "/", None, (_, _) => new(finish.Task));
        var plan = new EndpointPlan(new(), [endpoint], maxConcurrentRequests: 1);
        using var peer = new EndpointChecks(Ping);
        using var cancellation = new CancellationTokenSource();
        var serving = plan.ServeConnectionAsync(peer, cancellation.Token);
        cancellation.Cancel();
        try { await serving; throw new InvalidDataException("Cancellation ignored"); }
        catch (OperationCanceledException) { }
        await Send(plan, Ping, 503);
        finish.SetResult(new HttpResponse(204));
        await Send(plan, Ping, 204);
    }
}
