using Http11;

// The adapter controls each transport read. It has no parser and receives
// no hint about which octet is the last byte of the response.
sealed class WindowProbe(byte[] bytes, int width, string ending) : TestConnection(bytes, width)
{
    int fetched;
    bool ended;

    public override int Read(Span<byte> buffer)
    {
        int n = base.Read(buffer);
        fetched += n;
        if (n == 0 && !buffer.IsEmpty)
        {
            ended = true;
            if (ending == "error") throw new IOException("Scripted read failure");
        }
        return n;
    }

    public static async Task Run()
    {
        while (await Console.In.ReadLineAsync() is string line)
        {
            var args = line.Split(' ');
            var bytes = args[2] == "-" ? Array.Empty<byte>() : Convert.FromHexString(args[2]);
            string ending = args.Length == 4 ? args[3] : "";
            var stream = new WindowProbe(bytes, int.Parse(args[1]), ending);
            await using var client = new ClientConnection(stream, "example.org");
            string result;
            try
            {
                var reply = await client.SendAsync(new ClientRequest(args[0], "/1"));
                var body = reply.Body.IsEmpty ? "-" : Convert.ToHexStringLower(reply.Body.Span);
                result = $"{reply.StatusCode} {body}";
            }
            catch (Exception ex) when (stream.ended && ex is IOException or InvalidDataException)
            {
                result = "failed -";
            }
            if (stream.output.WrittenCount == 0) throw new InvalidOperationException("Missing request");
            bool ready = client.CanSend;
            if (!ready) await stream.CheckRefusal(client);
            string terminal = ending == "" ? "" : stream.ended ? $" {ending}" : " unread";
            Console.WriteLine($"{result} {stream.fetched} {(ready ? "ready" : "refused")}{terminal}");
        }
    }

    async Task CheckRefusal(ClientConnection client)
    {
        int sent = output.WrittenCount;
        try { await client.SendAsync(new ClientRequest("GET", "/2")); }
        catch (InvalidOperationException) when (!client.CanSend && sent == output.WrittenCount) { return; }
        throw new InvalidOperationException("Retired client sent another request");
    }
}
