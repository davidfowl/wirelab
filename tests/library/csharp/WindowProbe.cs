using Http11;

// The adapter controls each transport read. It has no parser and receives
// no hint about which octet is the last byte of the response.
sealed class WindowProbe(byte[] bytes, int width) : TestConnection(bytes, width)
{
    int fetched;

    public override int Read(Span<byte> buffer)
    {
        int n = base.Read(buffer);
        fetched += n;
        return n;
    }

    public static async Task Run()
    {
        while (await Console.In.ReadLineAsync() is string line)
        {
            var args = line.Split(' ');
            var stream = new WindowProbe(Convert.FromHexString(args[2]), int.Parse(args[1]));
            await using var client = new ClientConnection(stream, "example.org");
            var reply = await client.SendAsync(new ClientRequest(args[0], "/1"));
            var body = reply.Body.IsEmpty ? "-" : Convert.ToHexStringLower(reply.Body.Span);
            bool ready = client.CanSend;
            if (!ready) await stream.CheckRefusal(client);
            Console.WriteLine($"{reply.StatusCode} {body} {stream.fetched} {(ready ? "ready" : "refused")}");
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
