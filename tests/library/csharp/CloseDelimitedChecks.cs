using System.Text;
using Http11;

// RFC 9112 §6.3. A response with neither a length nor chunks ends when the
// server closes. Fault injection showed that no fast check read one (#89).
// Our client must return exactly the bytes sent, wherever the reads split.
static class CloseDelimitedChecks
{
    const string Head = "HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n";

    static async Task Exchange(string content, int width, int limit, bool stream)
    {
        var wire = Encoding.ASCII.GetBytes(Head + content);
        await using var client = new ClientConnection(new TestConnection(wire, width), "test",
            new() { MaxResponseBodyBytes = limit });
        var request = new ClientRequest("GET", "/");
        using var saved = new MemoryStream();
        string where = $"{content.Length} bytes, limit {limit}, read width {width}, {(stream ? "streamed" : "buffered")}";
        ClientResponse reply;
        try
        {
            reply = stream ? await client.DownloadAsync(request, saved) : await client.SendAsync(request);
        }
        // Too long is refused. The buffered and streamed calls share the rule.
        catch (Exception error) when (content.Length > limit && error is not (InvalidOperationException or ArgumentException)) { return; }
        if (content.Length > limit) throw new InvalidDataException($"Took too much: {where}");
        string received = Encoding.ASCII.GetString(stream ? saved.ToArray() : reply.Body.Span);
        if (received != content || reply.Trailers.Count != 0)
            throw new InvalidDataException($"Received {received.Length} bytes: {where}");
        if (client.CanSend) throw new InvalidDataException($"Reused a connection that ended the response: {where}");
    }

    public static async Task Check()
    {
        int count = 0;
        // More than one read buffer, so that a refill happens at any width.
        string large = string.Concat(Enumerable.Range(0, 3000).Select(i => $"{i} "));
        foreach (string content in new[] { "", "a", "0123456789", large })
            foreach (int width in new[] { 1, 7, Head.Length, Head.Length + 1, int.MaxValue })
                foreach (bool stream in new[] { false, true })
                    foreach (int limit in new[] { content.Length - 1, content.Length, content.Length + 1 }.Where(n => n >= 0))
                    {
                        await Exchange(content, width, limit, stream);
                        count++;
                    }
        Console.WriteLine($"{count} close-delimited responses passed at five read widths, buffered and streamed.");
    }
}
