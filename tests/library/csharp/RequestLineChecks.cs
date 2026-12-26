using System.Text;
using Http11;

sealed class RequestLineChecks(byte[] input, int width, bool suspend) : TestConnection(input, width)
{
    const string Fields = "\r\nHost: example.org\r\nX-Label: First\u00ff\r\n\r\n";
    const string Next = "GET /next HTTP/1.1\r\nHost: next.org\r\nX-Label: Second\r\n\r\n";

    // Force suspension between multi-byte runs as well as checking the
    // synchronous single-byte and whole-buffer paths.
    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        if (suspend) await Task.Yield();
        return await base.ReadAsync(buffer, token);
    }

    static async Task<List<HttpRequest>> Exchange(int width, string wire, params int[] statuses)
    {
        using var peer = new RequestLineChecks(Encoding.Latin1.GetBytes(wire), width, suspend: width == 64);
        var requests = new List<HttpRequest>();
        await HttpServer.ServeConnectionAsync(peer, new(), (request, _) =>
        {
            requests.Add(request);
            return ValueTask.FromResult(new HttpResponse(204));
        });

        // Each expected reply is bodyless, including the 505 sent to HEAD.
        string[] replies = Encoding.ASCII.GetString(peer.output.WrittenSpan).Split("\r\n\r\n");
        string context = $"width {width}, {wire.Length} bytes, input '{wire[..Math.Min(wire.Length, 64)]}'";
        if (requests.Count != statuses.Count(s => s == 204) ||
            replies.Length != statuses.Length + 1 || replies[^1] != "")
            throw new InvalidDataException($"Unexpected dispatch or reply count at {context}");
        for (int i = 0; i < statuses.Length; i++)
        {
            if (!replies[i].StartsWith($"HTTP/1.1 {statuses[i]} ", StringComparison.Ordinal) ||
                (statuses[i] >= 400 && !replies[i].Contains("\r\nConnection: close")))
                throw new InvalidDataException($"Expected {statuses[i]} at {context}, received {replies[i]}");
        }
        return requests;
    }

    public static async Task Check()
    {
        const string target = "http://origin.org/A%2Fb?Key=VaL";
        const string version = " HTTP/1.1";
        string longest = "/" + new string('a', 8192 - "GET /".Length - version.Length);
        foreach (int width in new[] { int.MaxValue, 1, 17, 64, 4095 })
        {
            // Inspect both requests after connection reuse and release of the read buffer.
            var pair = await Exchange(width, $"gEt {target} HTTP/1.2" + Fields + Next, 204, 204);
            var first = pair[0];
            if (first.Method != "gEt" || first.Target != target || first.Path != "/A%2Fb" ||
                first.QueryString != "?Key=VaL" || first.Authority != "origin.org" ||
                // An absolute-form target replaces the received Host (RFC 9112 §3.2.2, #134).
                !first.Headers.SequenceEqual([new HttpField("host", "origin.org"), new HttpField("x-label", "First\u00ff")]) ||
                pair[1].Method != "GET" || pair[1].Target != "/next" || pair[1].Authority != "next.org" ||
                pair[1].Headers[1] != new HttpField("x-label", "Second"))
                throw new InvalidDataException($"Changed request data at width {width}");

            // RFC 9112 §3 permits lenient whitespace parsing. Our profile requires a single SP.
            foreach (string line in new[]
            {
                "GET", "GET /", "GET / ", " / HTTP/1.1",
                " GET / HTTP/1.1", "GET  / HTTP/1.1", "GET /  HTTP/1.1", "GET / HTTP/1.1 ",
                "GET\t/ HTTP/1.1", "GET /\tHTTP/1.1", "GET  HTTP/1.1", "G@T / HTTP/1.1",
                "GET /# HTTP/1.1", "GET / HTTP/1.11", "GET / http/1.1", "GET / http/1.0", "GET / HTTP/1.0 "
            })
                await Exchange(width, line + Fields + Next, 400);
            await Exchange(width, "HEAD / HTTP/2.0" + Fields + Next, 505);

            // The local 8192-byte line limit excludes CRLF.
            var limit = await Exchange(width, "GET " + longest + version + Fields + Next, 204, 204);
            if (limit[0].Target != longest) throw new InvalidDataException("Truncated request target");
            await Exchange(width, "GET " + longest + "a" + version + Fields + Next, 414);

            await Exchange(width, "");
            await Exchange(width, "G", 400);
            await Exchange(width, Next, 204);
            await Exchange(width, Next + "GET / HTTP/1.1\r", 204, 400);
        }
        Console.WriteLine("Request-line grammar, retention, limits and EOF passed with whole, split, suspended and single-byte reads.");
    }
}
