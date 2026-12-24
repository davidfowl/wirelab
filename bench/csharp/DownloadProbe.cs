using Http11;
using System.Text;

static class DownloadProbe
{
    // Each request write starts one fixed-length reply. Do not feed bytes
    // for the next message into a client with no outstanding request.
    sealed class Peer(int size) : ProbeStream
    {
        readonly byte[] head = Encoding.ASCII.GetBytes($"HTTP/1.1 200 OK\r\nContent-Length: {size}\r\n\r\n");
        int remaining;
        public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
        {
            if (remaining != 0 || !buffer.Span.EndsWith("\r\n\r\n"u8))
                throw new InvalidDataException("Expected a single GET write");
            remaining = head.Length + size;
            return ValueTask.CompletedTask;
        }

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            int n = Math.Min(remaining, Math.Min(8192, buffer.Length));
            int h = Math.Clamp(remaining - size, 0, n);
            if (h > 0) head.AsSpan(size + head.Length - remaining, h).CopyTo(buffer.Span);
            buffer.Span[h..n].Fill((byte)'a');
            remaining -= n;
            return ValueTask.FromResult(n);
        }
    }

    sealed class Destination : ProbeStream
    {
        internal int Bytes;
        public override ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
        {
            if (data.Span.ContainsAnyExcept((byte)'a')) throw new InvalidDataException("Payload");
            Bytes += data.Length;
            return ValueTask.CompletedTask;
        }
    }

    public static async Task Run()
    {
        const int rounds = 64;
        var request = new ClientRequest("GET", "/");
        Console.WriteLine("body_bytes,mode,trial,requests,managed_bytes,bytes_per_request");
        foreach (int size in new[] { 1024, 128 * 1024, 1024 * 1024 })
        foreach (bool stream in new[] { false, true })
        {
            await using var client = new ClientConnection(new Peer(size), "example.org");
            using var sink = new Destination();
            void Exchange()
            {
                sink.Bytes = 0;
                var pending = stream ? client.DownloadAsync(request, sink) : client.SendAsync(request);
                if (!pending.IsCompleted) throw new InvalidOperationException("Thread-local sample invalid");
                var response = pending.GetAwaiter().GetResult();
                if (!stream) sink.WriteAsync(response.Body).GetAwaiter().GetResult();
                if (response.StatusCode != 200 || !client.CanSend || sink.Bytes != size ||
                    response.StreamedBytes != (stream ? size : (int?)null) ||
                    response.Body.Length != (stream ? 0 : size))
                    throw new InvalidDataException("Incomplete exchange");
            }

            for (int i = 0; i < 8; i++) Exchange();
            for (int trial = 1; trial <= 3; trial++)
            {
                long before = GC.GetAllocatedBytesForCurrentThread();
                for (int i = 0; i < rounds; i++) Exchange();
                long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
                Console.WriteLine($"{size},{(stream ? "download" : "buffered")},{trial},{rounds},{bytes},{bytes / (double)rounds}");
            }
        }
    }
}
