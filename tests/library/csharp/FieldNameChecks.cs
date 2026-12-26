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
        HttpField[] fields =
        [
            new("hOsT", "Example.org"), new("cOnNeCtIoN", "TE, Upgrade"),
            new("tE", "trailers"), new("UpGrAde", "Example/1"), new("exPeCt", "100-continue"),
            chunked ? new("tRaNsFeR-EnCoDiNg", "chunked") : new("cOnTeNt-LeNgTh", "3"),
            new("aCcEpT", "text/plain"), new("uSeR-aGeNt", "Sample/1"),
            new("aCcEpT-eNcOdInG", "gzip"), new("AcCePt-LaNgUaGe", "en-US"),
            new("HoSX", "A"), new("TeX", "B"), new("ConnectioX", "C"),
            new("Content-LengtX", "D"), new("Transfer-EncodinX", "E"),
            new("ExpecT-X", "F"), new("UpgradeX", "G"), new("AcceptX", "H"),
            new("User-AgenX", "I"), new("Accept-EncodinX", "J"), new("Accept-LanguagX", "K"),
            new("X-MiXeD", "Az\u0080\u00ff"), new("x-Mixed", "B")
        ];
        string head = string.Concat(fields.Select(f => $"{f.Name}: \t{f.Value} \r\n"));
        string body = chunked ? "3\r\nabc\r\n0\r\n\r\n" : "abc";
        var input = Encoding.Latin1.GetBytes($"POST / HTTP/1.1\r\n{head}\r\n{body}");
        using var server = new FieldNameChecks(input, width);
        var expected = fields.Select(f => new HttpField(f.Name.ToLowerInvariant(), f.Value));
        bool received = false;
        await HttpServer.ServeConnectionAsync(server, new() { MaxRequests = 1 }, (request, _) =>
        {
            received = request.Authority == "Example.org" && request.Headers.SequenceEqual(expected) &&
                request.Body.Span.SequenceEqual("abc"u8);
            return ValueTask.FromResult(new HttpResponse(204));
        });
        if (!received ||
            !server.output.WrittenSpan.StartsWith("HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 204 "u8))
            throw new InvalidDataException($"Changed request fields or framing at width {width}, chunked={chunked}");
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

    public static async Task Check()
    {
        const string token = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!#$%&'*+-.^_`|~";
        foreach (int width in new[] { 1, 8192 })
        {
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
