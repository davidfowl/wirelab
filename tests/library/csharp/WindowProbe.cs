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

    sealed class Destination(WindowProbe peer, bool reject) : TestConnection([])
    {
        public int First { get; private set; }
        public ReadOnlyMemory<byte> Data => output.WrittenMemory;

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
        {
            if (bytes.IsEmpty) throw new Exception("Empty destination write");
            if (First == 0) First = peer.fetched;
            if (reject) throw new IOException("Destination refused the write");
            return base.WriteAsync(bytes, token);
        }

        public override Task FlushAsync(CancellationToken token) => throw new Exception("Unexpected flush");
    }

    public static async Task Run(bool download)
    {
        while (await Console.In.ReadLineAsync() is string line)
        {
            var args = line.Split(' ');
            var bytes = args[2] == "-" ? Array.Empty<byte>() : Convert.FromHexString(args[2]);
            string ending = args.Length == 4 ? args[3] : "";
            var stream = new WindowProbe(bytes, int.Parse(args[1]), ending);
            await using var client = new ClientConnection(stream, "example.org");
            var sink = new Destination(stream, ending == "sink");
            string result;
            try
            {
                var request = new ClientRequest(args[0], "/1");
                var reply = download ? await client.DownloadAsync(request, sink) : await client.SendAsync(request);
                if (download && (!reply.Body.IsEmpty || reply.StreamedBytes != sink.Data.Length))
                    throw new Exception("Invalid download receipt");
                var data = download ? sink.Data : reply.Body;
                var body = data.IsEmpty ? "-" : Convert.ToHexStringLower(data.Span);
                result = $"{reply.StatusCode} {body}";
                if (download) result += $" {reply.Trailers.Count} {sink.First}";
            }
            catch (Exception ex) when ((download || stream.ended) && ex is IOException or InvalidDataException)
            {
                var prefix = sink.Data.IsEmpty ? "-" : Convert.ToHexStringLower(sink.Data.Span);
                result = download ? $"failed {prefix} 0 {sink.First}" : "failed -";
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
