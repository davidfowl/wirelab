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
        foreach (int width in new[] { 1, 8192 }) await Mixed(width);
        await Admission();
        await Cancellation(streaming: false);
        await Cancellation(streaming: true);
        Console.WriteLine("Endpoint dispatch, body limits, shared admission, output lifetime and cancellation passed.");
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

    // Hold the transport after handler return. Neither slots nor bytes may
    // become available to another request before this write completes.
    readonly TaskCompletionSource writing = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly TaskCompletionSource resume = new(TaskCreationOptions.RunContinuationsAsynchronously);
    bool pause;

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
    {
        if (pause)
        {
            writing.TrySetResult();
            await resume.Task.WaitAsync(token);
        }
        await base.WriteAsync(bytes, token);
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
