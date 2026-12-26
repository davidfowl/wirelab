using System.Text;
using Http11;

// RFC 9110 §§5.1, 5.5 and 5.6.2. The field name is an ASCII token.
// Case folding must never reach the value or merge repeated fields.
sealed class FieldNameChecks(byte[] bytes, int width) : TestConnection(bytes, width)
{
    internal static async Task CheckOne(string host, string name, int width, bool valid)
    {
        string fields = $"{host}: example.org\r\n{name}: \tAz\u00ff \r\n{name}: B\r\n";
        var input = Encoding.Latin1.GetBytes($"GET / HTTP/1.1\r\n{fields}Connection: close\r\n\r\n");
        using var server = new FieldNameChecks(input, width);
        IReadOnlyList<HttpField> received = [];
        await HttpServer.ServeConnectionAsync(server, new(), (request, _) =>
        {
            received = request.Headers;
            return ValueTask.FromResult(new HttpResponse(204));
        });
        if (!valid)
        {
            if (received.Count != 0 || !server.output.WrittenSpan.StartsWith("HTTP/1.1 400 "u8))
                throw new InvalidDataException("Invalid name reached the handler or wrong rejection");
            return;
        }

        string lower = name.ToLowerInvariant();
        HttpField[] expected = [new("host", "example.org"), new(lower, "Az\u00ff"), new(lower, "B"), new("connection", "close")];
        if (!received.SequenceEqual(expected) || !server.output.WrittenSpan.StartsWith("HTTP/1.1 204 "u8))
            throw new InvalidDataException($"Changed request fields for {name} at width {width}");

        var reply = Encoding.Latin1.GetBytes($"HTTP/1.1 200 OK\r\n{fields}Connection: close\r\n\r\n");
        await using var client = new ClientConnection(new TestConnection(reply, width), "example.org");
        var response = await client.SendAsync(new ClientRequest("GET", "/"));
        if (!response.Headers.SequenceEqual(expected)) throw new InvalidDataException("Changed response fields");
    }

    static async Task CheckCommonNames(int width, bool chunked)
    {
        // RFC 9110 §§5.1, 5.5. A common name and a token that happens to
        // share its length or prefix must both reach the handler intact.
        HttpField[] content =
        [
            chunked ? new("tRaNsFeR-EnCoDiNg", "chunked") : new("cOnTeNt-LeNgTh", "3"),
            new("cOnTeNt-TyPe", "text/plain; charset=UTF-8"), new("Content-TypX", "Az\u00ff")
        ];
        HttpField[] fields =
        [
            new("hOsT", "Example.org"), new("cOnNeCtIoN", "TE, Upgrade"),
            new("tE", "trailers"), new("UpGrAde", "Example/1"), new("exPeCt", "100-continue"),
            ..content,
            new("aCcEpT", "text/plain"), new("uSeR-aGeNt", "Sample/1"),
            new("aCcEpT-eNcOdInG", "gzip"), new("AcCePt-LaNgUaGe", "en-US"),
            new("HoSX", "A"), new("TeX", "B"), new("ConnectioX", "C"),
            new("Content-LengtX", "D"), new("Transfer-EncodinX", "E"),
            new("ExpecT-X", "F"), new("UpgradeX", "G"), new("AcceptX", "H"),
            new("User-AgenX", "I"), new("Accept-EncodinX", "J"), new("Accept-LanguagX", "K"),
            new("X-MiXeD", "Az\u0080\u00ff"), new("x-Mixed", "B")
        ];
        static string Lines(HttpField[] headers) => string.Concat(headers.Select(f => $"{f.Name}: \t{f.Value} \r\n"));
        static IEnumerable<HttpField> Expected(HttpField[] headers) =>
            headers.Select(f => new HttpField(f.Name.ToLowerInvariant(), f.Value));
        string body = chunked ? "3\r\nabc\r\n0\r\n\r\n" : "abc";
        var input = Encoding.Latin1.GetBytes($"POST / HTTP/1.1\r\n{Lines(fields)}\r\n{body}");
        using var server = new FieldNameChecks(input, width);
        bool received = false;
        await HttpServer.ServeConnectionAsync(server, new() { MaxRequests = 1 }, (request, _) =>
        {
            received = request.Authority == "Example.org" && request.Headers.SequenceEqual(Expected(fields)) &&
                request.Body.Span.SequenceEqual("abc"u8);
            return ValueTask.FromResult(new HttpResponse(204));
        });
        if (!received ||
            !server.output.WrittenSpan.StartsWith("HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 204 "u8))
            throw new InvalidDataException($"Changed request fields or framing at width {width}, chunked={chunked}");

        var reply = Encoding.Latin1.GetBytes($"HTTP/1.1 200 OK\r\n{Lines(content)}\r\n{body}");
        await using var client = new ClientConnection(new TestConnection(reply, width), "example.org");
        var response = await client.SendAsync(new ClientRequest("GET", "/"));
        if (!response.Headers.SequenceEqual(Expected(content)) || !response.Body.Span.SequenceEqual("abc"u8))
            throw new InvalidDataException($"Changed response fields or framing at width {width}, chunked={chunked}");
    }

    static async Task CheckRetention(int width)
    {
        // Retain two full sections through scratch reuse and a final Host-only request.
        static string Post(string tag) =>
            $"POST /?{tag}?raw HTTP/1.1\r\nHost: example.org\r\nTransfer-Encoding: chunked\r\n" +
            string.Concat(Enumerable.Range(0, 98).Select(i => $"X-Order: {tag}{i}\r\n")) +
            $"\r\n0\r\nX-Trace: {tag}1\r\nX-Trace: {tag}2\r\n\r\n";
        var bytes = Encoding.ASCII.GetBytes(Post("A") + Post("B") + "GET / HTTP/1.1\r\nHost: example.org\r\n\r\n");
        using var server = new FieldNameChecks(bytes, width);
        List<HttpRequest> saved = [];
        await HttpServer.ServeConnectionAsync(server, new() { MaxRequests = 3 }, (request, _) =>
        {
            saved.Add(request);
            return ValueTask.FromResult(new HttpResponse(204));
        });
        if (saved.Count != 3 || saved[2].Headers.Count != 1 || saved[2].Trailers.Count != 0 ||
            !saved[2].QuerySpan.IsEmpty || !(saved[2] with { Target = "/?" }).QuerySpan.SequenceEqual("?"))
            throw new InvalidDataException("Request state crossed a pipeline boundary");

        foreach (var (request, tag) in saved.Zip(new[] { "A", "B" }))
        {
            var fields = Enumerable.Range(0, 98).Select(i => new HttpField("x-order", $"{tag}{i}"));
            HttpField[] trailers = [new("x-trace", tag + "1"), new("x-trace", tag + "2")];
            if (!request.Headers.Skip(2).SequenceEqual(fields) || !request.Trailers.SequenceEqual(trailers) ||
                !request.QuerySpan.SequenceEqual($"?{tag}?raw") || !request.QuerySpan.SequenceEqual(request.QueryString))
                throw new InvalidDataException($"Changed retained fields or query at width {width}");
        }
    }

    static async Task CheckProjection(int width)
    {
        string[] names = ["X-Trace", "Host", "X-Absent"];
        var projection = HeaderProjection.Select(names);
        names[0] = "X-Unused";
        var bytes = Encoding.Latin1.GetBytes(
            "POST http://b.test/one?q HTTP/1.1\r\nHost: a.test\r\nX-Trace: A\r\n" +
            "X-Unused: " + new string('p', 4096) + "\r\nX-TRACE:\r\nx-trace: Bÿ\r\n" +
            "Transfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\nX-Note: end\r\n\r\n" +
            "GET /two HTTP/1.1\r\nHost: c.test\r\nConnection: close\r\n\r\n");
        using var server = new FieldNameChecks(bytes, width);
        List<ProjectedRequest> saved = [];
        await HttpServer.ServeProjectedConnectionAsync(server, new(), projection, async (request, _) =>
        {
            await Task.Yield();
            saved.Add(request);
            return new HttpResponse(204);
        });
        HttpField[] expected = [new("host", "b.test"), new("x-trace", "A"), new("x-trace", ""), new("x-trace", "Bÿ")];
        if (saved.Count != 2 || saved[0].Authority != "b.test" || !saved[0].SelectedHeaders.SequenceEqual(expected) ||
            !saved[0].Body.Span.SequenceEqual("abc"u8) || !saved[0].QuerySpan.SequenceEqual("?q") ||
            !saved[0].Trailers.SequenceEqual([new HttpField("x-note", "end")]) ||
            !saved[1].SelectedHeaders.SequenceEqual([new HttpField("host", "c.test")]))
            throw new InvalidDataException("Projection did not retain values across requests");
        List<string> values = [];
        foreach (var value in saved[0].Values("x-TRACE")) values.Add(value);
        if (!values.SequenceEqual(["A", "", "Bÿ"]) || saved[0].Values("x-absent").MoveNext())
            throw new InvalidDataException("Projection changed duplicate or empty values");
        try
        {
            saved[0].Values("x-unused");
            throw new InvalidDataException("Projection silently accepted an undeclared lookup");
        }
        catch (ArgumentException) { }

        // Same bad-name and framing refusals on both plans, even when no
        // field is requested. No callback can observe those heads.
        foreach (var plan in new[] { HeaderProjection.None, projection.ForPath("/", HeaderProjection.None) })
        foreach (string line in new[] { "X A: x", "Content-Length: x", "Host: b.test" })
        {
            var invalid = Encoding.ASCII.GetBytes($"GET / HTTP/1.1\r\nHost: a.test\r\n{line}\r\n\r\n");
            using var peer = new FieldNameChecks(invalid, width);
            await HttpServer.ServeProjectedConnectionAsync(peer, new(), plan,
                (_, _) => throw new InvalidOperationException());
            if (!peer.output.WrittenSpan.StartsWith("HTTP/1.1 400 "u8))
                throw new InvalidDataException("Projection changed request refusal");
        }
    }

    static async Task CheckPathProjection(int width)
    {
        var trace = HeaderProjection.Select("X-Trace", "X-Absent");
        var plan = HeaderProjection.Select("Host").ForPath("/one", trace).ForPath("/two", HeaderProjection.None);
        foreach (var path in new[] { "", "*", "one", "/one", "/one?q", "/one#", "/%xy", "/a b", "/" + new string('a', 8192) })
        {
            try
            {
                plan.ForPath(path, trace);
                throw new InvalidDataException("Invalid or duplicate path accepted");
            }
            catch (ArgumentException) { }
        }
        try
        {
            HeaderProjection.None.ForPath("/", plan);
            throw new InvalidDataException("Nested path plan accepted");
        }
        catch (ArgumentException) { }

        string[] targets = ["http://example.org/one?q", "/two", "/ONE", "/%6fne", "/one/", "/one"];
        var bytes = Encoding.ASCII.GetBytes(string.Concat(targets.Select((target, i) =>
            $"POST {target} HTTP/1.1\r\nHost: example.org\r\nX-Trace: {i}\r\nx-trace: end\r\nContent-Length: 1\r\n\r\na")));
        using var server = new FieldNameChecks(bytes, width);
        var budget = new RequestBodyBudget(1);
        var options = new ServerOptions { MaxRequests = targets.Length, MaxBodyBytes = 1, BodyBudget = budget };
        List<ProjectedRequest> saved = [];
        await HttpServer.ServeProjectedConnectionAsync(server, options, plan, (request, _) =>
        {
            if (budget.Available != 0) throw new InvalidDataException("Path bypassed shared body budget");
            saved.Add(request);
            return ValueTask.FromResult(new HttpResponse(204));
        });
        if (saved.Count != targets.Length || budget.Available != 1)
            throw new InvalidDataException("Missing projected request or budget refund");

        for (int i = 0; i < saved.Count; i++)
        {
            var request = saved[i];
            HttpField[] expected = i switch
            {
                0 or 5 => [new("x-trace", i.ToString()), new("x-trace", "end")],
                1 => [],
                _ => [new("host", "example.org")]
            };
            if (request.Target != targets[i] || !request.SelectedHeaders.SequenceEqual(expected))
                throw new InvalidDataException("Wrong path selection");
            if (i is 0 or 5)
            {
                if (request.Path != "/one" || !request.Values("X-Trace").MoveNext() || request.Values("X-Absent").MoveNext())
                    throw new InvalidDataException("Path changed declared values");
            }
            try
            {
                request.Values(i is 0 or 5 ? "Host" : "X-Trace");
                throw new InvalidDataException("Projection used another path's declarations");
            }
            catch (ArgumentException) { }
        }
    }

    public static async Task Check()
    {
        await EndpointChecks.Check();
        foreach (string[] names in new string[][] { [""], ["X A"], ["x", "X"], [new string('x', 8192)],
            Enumerable.Range(0, 100).Select(i => new string('x', 660) + i).ToArray() })
        {
            try
            {
                HeaderProjection.Select(names);
                throw new InvalidDataException("Invalid projection accepted");
            }
            catch (ArgumentException) { }
        }
        const string token = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!#$%&'*+-.^_`|~";
        foreach (int width in new[] { 1, 8192 })
        {
            await CheckProjection(width);
            await CheckPathProjection(width);
            await CheckRetention(width);
            await CheckCommonNames(width, chunked: false);
            await CheckCommonNames(width, chunked: true);
            for (int mask = 0; mask < 16; mask++)
            {
                string host = new("host".Select((c, i) => (mask & (1 << i)) == 0 ? c : char.ToUpperInvariant(c)).ToArray());
                await CheckOne(host, new string('A', (1 << (mask % 8))) + token, width, true);
            }
            await CheckOne("Host", "Host-X", width, true);
            await CheckOne("Host", "X-Host", width, true);
            for (int b = 0; b < 256; b++)
            {
                // A colon would start the value instead of extending the name.
                if (b != ':') await CheckOne("Host", $"X{(char)b}Z", width, token.Contains((char)b));
            }
        }
        Console.WriteLine("Field name normalization passed common names, near matches, all Host casings and 255 non-delimiter bytes at two read widths.");
    }
}
