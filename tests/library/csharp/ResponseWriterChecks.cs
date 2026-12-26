using System.Buffers.Text;
using System.Text;
using Http11;

sealed class ResponseWriterChecks(byte[] input) : TestConnection(input)
{
    // Compare the entire wire image, allowing only the current Date to vary.
    internal static ReadOnlySpan<byte> Reply(ReadOnlySpan<byte> bytes, bool failed, string expected)
    {
        var prefix = failed ? "HTTP/1.1 500 \r\nDate: "u8 : "HTTP/1.1 200 OK\r\nDate: "u8;
        if (!bytes.StartsWith(prefix) ||
            !Utf8Parser.TryParse(bytes[prefix.Length..], out DateTimeOffset _, out int count, 'R') || count != 29)
            throw new InvalidDataException("Unexpected status or date");
        bytes = bytes[(prefix.Length + count)..];
        var payload = Encoding.UTF8.GetBytes("\r\n" + expected);
        if (!bytes.StartsWith(payload)) throw new InvalidDataException("Incorrect response framing or body");
        return bytes[payload.Length..];
    }

    static async Task Run(string method, int status, int size, ResponseBodyWriter writer,
        int expectedCalls, string expected = null, bool trailers = false)
    {
        const string next = "GET /next HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n\r\n";
        string offer = trailers ? "Connection: TE\r\nTE: trailers\r\n" : "";
        var input = Encoding.ASCII.GetBytes($"{method} / HTTP/1.1\r\nHost: example.org\r\n{offer}\r\n{next}");
        using var stream = new ResponseWriterChecks(input);
        int calls = 0, requests = 0;
        bool wrongDestination = false;
        int Write(Span<byte> destination)
        {
            calls++;
            wrongDestination |= destination.Length != size || stream.output.WrittenCount != 0;
            return writer(destination);
        }

        await HttpServer.ServeConnectionAsync(stream, new ServerOptions(), (request, _) =>
        {
            requests++;
            if (request.Path == "/next") return ValueTask.FromResult(new HttpResponse(200, "ok"u8.ToArray()));
            var response = HttpResponse.Write(size, Write, status);
            if (trailers) response.Trailers.Add(new("X-End", "yes"));
            return ValueTask.FromResult(response);
        });

        if (wrongDestination) throw new InvalidDataException("Expected an exact span before commitment");
        bool failed = expected == null;
        var rest = Reply(stream.output.WrittenSpan, failed, expected ?? "Connection: close\r\nContent-Length: 0\r\n\r\n");
        if (!failed) rest = Reply(rest, false, "Connection: close\r\nContent-Length: 2\r\n\r\nok");
        if (!rest.IsEmpty || calls != expectedCalls || requests != (failed ? 1 : 2))
            throw new InvalidDataException($"{method} {status} callback, dispatch or response count changed");
    }

    static void CheckMetadata()
    {
        var original = new HttpResponse(200);
        var copy = original with { };
        var independent = new HttpResponse(200);
        if (copy != original || original == independent ||
            copy.GetHashCode() != original.GetHashCode())
            throw new InvalidDataException("Response record identity changed");

        var map = new Dictionary<HttpResponse, int> { [original] = 1 };
        copy.Headers.Add(new("X-Field", "one"));
        original.Trailers.Add(new("X-End", "two"));
        if (original.Headers.Single().Value != "one" || copy.Trailers.Single().Value != "two" ||
            independent.Headers.Count != 0 || independent.Trailers.Count != 0 ||
            !map.ContainsKey(copy) || original == (original with { StatusCode = 201 }))
            throw new InvalidDataException("Response metadata lost its owner");

        var shared = HttpResponse.Write(3, static span => { span.Fill(1); return span.Length; });
        var readers = new List<HttpField>[32];
        Parallel.For(0, readers.Length, i => readers[i] = shared.Headers);
        if (readers.Any(list => !ReferenceEquals(shared.Headers, list)) ||
            (shared with { }).ContentLength != 3)
            throw new InvalidDataException("Concurrent readers disagree on response metadata");
    }

    public static async Task Check()
    {
        CheckMetadata();
        foreach (var text in new[] { "Hello, 世界!", new string('λ', 32769) })
        {
            int n = Encoding.UTF8.GetByteCount(text);
            await Run("GET", 200, n, span => Encoding.UTF8.GetBytes(text, span), 1, $"Content-Length: {n}\r\n\r\n{text}");
        }
        await Run("HEAD", 200, 17, _ => 17, 0, "Content-Length: 17\r\n\r\n", trailers: true);
        await Run("GET", 200, 3, span => Encoding.UTF8.GetBytes("abc", span), 1,
            "Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n3\r\nabc\r\n0\r\nX-End: yes\r\n\r\n", trailers: true);

        foreach (int status in new[] { 204, 205, 304 }) await Run("GET", status, 1, _ => 1, 0);
        await Run("GET", 200, 3, span => { span.Fill(1); throw new IOException(); }, 1, trailers: true);
        await Run("GET", 200, 3, span => Encoding.UTF8.GetBytes("ab", span), 1);
        await Run("GET", 200, 3, _ => 4, 1);
        Console.WriteLine("Response writer passed UTF-8, large body, HEAD, trailers, successors and six precommit failures");
    }
}
