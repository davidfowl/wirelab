using System.Text;
using Http11;

// The shared parser has different extension policies for requests and
// responses. See spec/FRAMING.md and RFC 9112 §7.1.1.
sealed class ChunkLineChecks(byte[] bytes, int width) : TestConnection(bytes, width)
{
    const string Upload = "POST / HTTP/1.1\r\nHost: test\r\nTransfer-Encoding: chunked\r\n\r\n";
    const string Download = "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n";
    const string Next = "GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";

    static async Task UploadCheck(string chunks, int width, int status)
    {
        using var peer = new ChunkLineChecks(Encoding.Latin1.GetBytes(Upload + chunks + Next), width);
        var requests = new List<HttpRequest>();
        await HttpServer.ServeConnectionAsync(peer, new(), (request, _) =>
        {
            requests.Add(request);
            return ValueTask.FromResult(new HttpResponse(204));
        });

        string[] replies = Encoding.Latin1.GetString(peer.output.WrittenSpan).Split("\r\n\r\n");
        int expected = status == 204 ? 2 : 1;
        if (replies.Length != expected + 1 || replies[^1] != "" ||
            !replies[0].StartsWith($"HTTP/1.1 {status} ") || !replies[^2].Contains("\r\nConnection: close"))
            throw new InvalidDataException($"Expected {status} at read width {width}, got {replies[0]}");
        if (status == 204)
        {
            if (requests.Count != 2 || requests[1].Path != "/next" || !replies[1].StartsWith("HTTP/1.1 204 "))
                throw new InvalidDataException("Lost successor");
            Contents(requests[0].Body, requests[0].Trailers);
        }
        else if (requests.Count != 0) throw new InvalidDataException("Invalid upload reached handler");
    }

    static void Contents(ReadOnlyMemory<byte> body, IReadOnlyList<HttpField> trailers)
    {
        if (!body.Span.SequenceEqual("0123456789abcdef"u8) ||
            !trailers.SequenceEqual([new HttpField("x-end", "yes")]))
            throw new InvalidDataException("Changed content or trailer");
    }

    static async Task LargestChunk()
    {
        const int size = 16 * 1024 * 1024;
        byte[] wire = [.. Encoding.ASCII.GetBytes(Upload + "1000000\r\n"), .. new byte[size], .. "\r\n0\r\n\r\n"u8];
        using var peer = new ChunkLineChecks(wire, int.MaxValue);
        int received = -1;
        await HttpServer.ServeConnectionAsync(peer, new(), (request, _) =>
        {
            received = request.Body.Length;
            return ValueTask.FromResult(new HttpResponse(204));
        });
        if (received != size || !peer.output.WrittenSpan.StartsWith("HTTP/1.1 204 "u8))
            throw new InvalidDataException($"A chunk of the body limit gave the handler {received} bytes");
    }

    public static async Task Check()
    {
        // The second size fills the full line, including leading zeros.
        const string first = "000A \t; flag ; k = \"\\\";\u0080\u00ff\"\r\n0123456789\r\n";
        string middle = new string('0', 8191) + "6\r\nabcdef\r\n";
        const string trailers = "X-End: yes\r\n\r\n";
        string chunks = "000A\r\n0123456789\r\n" + middle + "00\r\n" + trailers;
        string extended = first + middle + "00;end\r\n" + trailers;
        string[] malformed = ["1;k=", "1;k=\"open", "1;\u00ff"];
        foreach (int width in new[] { 1, 7, 8192 })
        {
            await UploadCheck(chunks, width, 204);
            await UploadCheck(chunks.Replace("000A", "000a"), width, 204);
            await UploadCheck(extended, width, 400);
            await using (var client = new ClientConnection(new TestConnection(Encoding.Latin1.GetBytes(Download + extended), width), "test"))
            {
                var reply = await client.SendAsync(new ClientRequest("GET", "/"));
                Contents(reply.Body, reply.Trailers);
            }
            // A malformed extension is refused in a response too. Each line has
            // its data, so only the extension can be the reason.
            foreach (string line in malformed)
            {
                await using var client = new ClientConnection(
                    new TestConnection(Encoding.Latin1.GetBytes(Download + line + "\r\na\r\n0\r\n\r\n"), width), "test");
                try { await client.SendAsync(new ClientRequest("GET", "/")); }
                catch (InvalidDataException) { continue; }
                throw new InvalidDataException($"The client took the chunk line {line} at read width {width}");
            }

            foreach (string line in (string[])["", " 1", "+1", "1 ", "1\t", "1;", "1;a", "1;a=b", "1 ;a", "0x1", "1g", .. malformed])
                await UploadCheck(line + "\r\na\r\n0\r\n\r\n", width, 400);
            foreach (string line in new[] { "1000001", "ffffffff", "100000000", new string('F', 8192) })
                await UploadCheck(line + "\r\n", width, 413);
        }
        // One chunk of exactly the body limit is served. One byte more is refused above.
        await LargestChunk();
        Console.WriteLine("Chunk lines passed 64 uploads and 12 downloads at three read widths.");
    }
}
