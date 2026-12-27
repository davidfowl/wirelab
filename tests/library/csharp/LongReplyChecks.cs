using System.Text;
using Http11;

// A long reply with a length is read straight into its body. Vary where each read
// ends, cut the reply short, and send one byte too many (RFC 9112 §§6.3, 9.2).
sealed class LongReplyChecks(byte[] bytes, int width) : TestConnection(bytes, width)
{
    int fetched, largest;

    public override int Read(Span<byte> buffer)
    {
        largest = Math.Max(largest, buffer.Length);
        int count = base.Read(buffer);
        fetched += count;
        return count;
    }

    static byte[] Reply(int length, int sent)
    {
        var head = Encoding.ASCII.GetBytes($"HTTP/1.1 200 OK\r\nContent-Length: {length}\r\n\r\n");
        var bytes = new byte[head.Length + sent];
        head.CopyTo(bytes, 0);
        for (int i = 0; i < sent; i++) bytes[head.Length + i] = (byte)(i * 31 + (i >> 8));
        return bytes;
    }

    static async Task<bool> Ends<T>(ValueTask<ClientResponse> reply) where T : Exception
    {
        try { await reply; return false; }
        catch (T) { return true; }
    }

    public static async Task Check()
    {
        int checks = 0;
        foreach (int length in new[] { 8192, 8193, 12288, 12289, 16384, 16385, 32768, 40000, 65536, 100_003, 300_000 })
        foreach (int width in new[] { 1, 977, 4096, 8191, 8192, 32768, int.MaxValue })
        foreach (int change in new[] { 0, -1, -length / 2, 1 })
        {
            var bytes = Reply(length, length + change);
            var stream = new LongReplyChecks(bytes, width);
            await using var client = new ClientConnection(stream, "example.org");
            var sending = client.SendAsync(new ClientRequest("GET", "/"));
            string name = $"length {length}, width {width}, change {change}";
            if (change < 0)
            {
                if (!await Ends<EndOfStreamException>(sending) || client.CanSend) throw new Exception("Accepted a cut reply: " + name);
            }
            else
            {
                var body = (await sending).Body;
                if (!body.Span.SequenceEqual(bytes.AsSpan(bytes.Length - length - change, length))) throw new Exception("Wrong body: " + name);
                // The extra byte stays unseen only if a read ended just before it.
                bool seen = stream.fetched == bytes.Length;
                if (client.CanSend != (change == 0 || !seen)) throw new Exception("Wrong reuse: " + name);
                if (change == 1 && width == int.MaxValue && !seen) throw new Exception("Left the extra byte unread: " + name);
            }
            checks++;
        }

        // The peer promises 16 MiB and sends little. Our memory follows what came.
        foreach (int sent in new[] { 0, 1, 9000 })
        {
            var stream = new LongReplyChecks(Reply(16 << 20, sent), int.MaxValue);
            await using var client = new ClientConnection(stream, "example.org");
            long before = GC.GetTotalAllocatedBytes(precise: true);
            if (!await Ends<EndOfStreamException>(client.SendAsync(new ClientRequest("GET", "/")))) throw new Exception("Accepted a promise");
            long used = GC.GetTotalAllocatedBytes(precise: true) - before;
            if (used > 256 << 10 || stream.largest > 32 << 10) throw new Exception($"A promise of 16 MiB took {used} bytes, window {stream.largest}");
            checks++;
        }

        // A limit applies to the declared length, before anything is read into the body.
        var refused = new LongReplyChecks(Reply(20_000, 20_000), int.MaxValue);
        await using var limited = new ClientConnection(refused, "example.org", new() { MaxResponseBodyBytes = 19_999 });
        if (!await Ends<InvalidDataException>(limited.SendAsync(new ClientRequest("GET", "/"))) || refused.largest > 8192)
            throw new Exception("Read a reply over the limit");
        Console.WriteLine($"{checks + 1} long reply checks passed");
    }
}
