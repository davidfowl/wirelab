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
            throw new InvalidDataException("Changed request fields");

        var reply = Encoding.Latin1.GetBytes($"HTTP/1.1 200 OK\r\n{fields}Connection: close\r\n\r\n");
        await using var client = new ClientConnection(new TestConnection(reply, width), "example.org");
        var response = await client.SendAsync(new ClientRequest("GET", "/"));
        if (!response.Headers.SequenceEqual(expected)) throw new InvalidDataException("Changed response fields");
    }

    public static async Task Check()
    {
        const string token = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!#$%&'*+-.^_`|~";
        foreach (int width in new[] { 1, 8192 })
        {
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
        Console.WriteLine("Field name normalization passed all Host casings and 255 non-delimiter bytes at two read widths.");
    }
}
