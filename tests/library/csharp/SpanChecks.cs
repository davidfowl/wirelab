using System.Text;
using System.Text.Json;
using Http11;

// Compare the public wire behavior to the scalar alphabets, independent of
// the vector width and the search sets selected by the runtime.
sealed class SpanChecks(byte[] input, int width = 8192) : TestConnection(input, width)
{
    const string Token = "!#$%&'*+-.^_`|~";
    const string RegName = "-._~!$&'()*+;=";
    const string Component = RegName + ",:@/?";
    static byte[] Request(string target, string host, string version = "1.1") =>
        Encoding.Latin1.GetBytes($"GET {target} HTTP/{version}\r\nHost: {host}\r\nConnection: close\r\n\r\n");
    static readonly byte[] Get = Request("/", "example.org");

    static async Task Target(string target, bool valid, int width, string host = "example.org",
        string version = "1.1", string absolutePath = null)
    {
        using var peer = new SpanChecks(Request(target, host, version), width);
        HttpRequest seen = null;
        await HttpServer.ServeConnectionAsync(peer, new(), (request, _) =>
        {
            seen = request;
            return ValueTask.FromResult(new HttpResponse(204));
        });
        int query = target.IndexOf('?');
        if (query < 0) query = target.Length;
        bool matches = valid
            ? seen?.Authority == host && seen.Target == target &&
              seen.Path == (absolutePath ?? target[..query]) && seen.QueryString == target[query..] &&
              peer.output.WrittenSpan.StartsWith("HTTP/1.1 204 "u8)
            : seen == null && peer.output.WrittenSpan.StartsWith("HTTP/1.1 400 "u8);
        if (!matches)
            throw new InvalidDataException($"Request {JsonSerializer.Serialize(new { target, host })}, read {width}, expected {(valid ? 204 : 400)}");
    }

    static async Task Field(string name, string value, bool valid)
    {
        using var peer = new SpanChecks(Get);
        var response = new HttpResponse(200);
        response.Headers.Add(new(name, value));
        await HttpServer.ServeConnectionAsync(peer, new(), (_, _) => ValueTask.FromResult(response));
        string field = valid ? $"{name}: {value}\r\n" : "";
        try
        {
            if (!ResponseWriterChecks.Reply(peer.output.WrittenSpan, !valid,
                $"Connection: close\r\n{field}Content-Length: 0\r\n\r\n").IsEmpty)
                throw new InvalidDataException("Unexpected suffix");
        }
        catch (InvalidDataException ex)
        {
            throw new InvalidDataException($"Field {JsonSerializer.Serialize(new { name, value })}, expected {(valid ? 200 : 500)}", ex);
        }
    }

    public static async Task Check()
    {
        // RFC 9110 §§5.5, 5.6.2 and RFC 3986 §§2.1, 3.2.2, 3.3, 3.4.
        // The writer's ASCII profile permits HTAB and visible text with spaces.
        await Field("X", "", true);
        await Field("", "v", false);
        foreach (int width in new[] { 1, 8192 })
        {
            await Target("http://example.org", true, width, absolutePath: "/");
            await Target("http://example.org?q=/", true, width, absolutePath: "/");
            await Target("http://example.org/p?q", true, width, absolutePath: "/p");
            // An invalid target byte is rejected before version selection.
            await Target("/a#b", false, width, version: "2.0");
            await Target("/a\u00ffb", false, width, version: "2.0");
        }
        foreach (int n in new[] { 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65 })
        {
            string pad = new('a', n - 1);
            foreach (char c in Enumerable.Range(0, 256).Select(i => (char)i).Append('\u0141').Append('\uffff'))
            {
                bool token = char.IsAsciiLetterOrDigit(c) || Token.Contains(c);
                await Field(pad + c, "v", token);
                await Field("X", pad + c, c == '\t' || c is >= ' ' and <= '~');
                if (c > 255) continue;
                // ':' would terminate the incoming name instead of extending it.
                if (c != ':') await FieldNameChecks.CheckOne("Host", pad + c, 8192, token);
                bool valid = char.IsAsciiLetterOrDigit(c) || Component.Contains(c);
                await Target("/" + pad[1..] + c, valid, 8192);
                await Target("/?" + pad[2..] + c, valid, 8192);
                // Keep the candidate inside the host so it cannot become
                // trailing whitespace or the start of an empty port.
                await Target("/", char.IsAsciiLetterOrDigit(c) || RegName.Contains(c), 8192, pad[1..] + c + "z");
            }
            await Target("/", true, 1, pad + "%2f%Af");
            await Target("/", false, 1, pad + "%Af%G0");
            await Field(pad + " " + pad, "v", false);
            await Field("X", pad + "\t" + pad + "~", true);
            await Field("X", pad + "\t" + pad + "\u007f", false);
            foreach (string prefix in new[] { "/" + pad, "/?" + pad[1..] })
            foreach (int width in new[] { 1, 8192 })
            {
                await Target(prefix + "%2f%Af?x=%20", true, width);
                foreach (string bad in new[] { "%", "%0", "%x0", "%0x", "%20%G0", "%20[tail" })
                    await Target(prefix + bad, false, width);
            }
        }
        Console.WriteLine("Host, path, query, percent escape and field scans passed at 12 lengths around vector boundaries.");
    }
}
