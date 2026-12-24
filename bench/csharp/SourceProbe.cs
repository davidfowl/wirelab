using Http11;
using System.Buffers.Text;

static class SourceProbe
{
    sealed class Source : ProbeStream
    {
        internal int Remaining;
        public override ValueTask<int> ReadAsync(Memory<byte> data, CancellationToken token = default)
        {
            int n = Math.Min(Remaining, data.Length);
            data.Span[..n].Fill((byte)'a');
            Remaining -= n;
            return ValueTask.FromResult(n);
        }
    }

    sealed class Peer(int size, bool chunked) : ProbeStream
    {
        int left;
        bool head = true, ended;
        public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
        {
            var data = buffer.Span;
            if (head)
            {
                if (!data.StartsWith("POST / HTTP/1.1\r\n"u8) ||
                    data.EndsWith("Transfer-Encoding: chunked\r\n\r\n"u8) != chunked)
                    throw new InvalidDataException("Unexpected request head");
                head = false;
                left = size;
                ended = false;
                return ValueTask.CompletedTask;
            }
            if (ended) throw new InvalidDataException("Write after terminator");
            if (chunked)
            {
                if (!Utf8Parser.TryParse(data, out int length, out int digits, 'x') ||
                    !data[digits..].StartsWith("\r\n"u8) || !data.EndsWith("\r\n"u8) ||
                    length != data.Length - digits - 4)
                    throw new InvalidDataException("Invalid chunk");
                data = data[(digits + 2)..^2];
                ended = length == 0;
            }
            if (data.Length > left || data.ContainsAnyExcept((byte)'a'))
                throw new InvalidDataException("Invalid payload");
            left -= data.Length;
            return ValueTask.CompletedTask;
        }

        public override ValueTask<int> ReadAsync(Memory<byte> data, CancellationToken token = default)
        {
            if (head || left != 0 || ended != chunked) throw new InvalidDataException("Incomplete upload");
            head = true;
            var reply = "HTTP/1.1 204 No Content\r\n\r\n"u8;
            reply.CopyTo(data.Span);
            return ValueTask.FromResult(reply.Length);
        }
    }

    internal static async Task Run()
    {
        const int rounds = 64;
        Console.WriteLine("body_bytes,mode,trial,requests,managed_bytes,bytes_per_request");
        foreach (int size in new[] { 1024, 128 * 1024, 1024 * 1024 })
        foreach (bool chunked in new[] { false, true })
        {
            await using var client = new ClientConnection(new Peer(size, chunked), "example.org");
            using var source = new Source();
            var request = new ClientRequest("POST", "/") { Upload = new(source, chunked ? null : size) };
            void Exchange()
            {
                source.Remaining = size;
                var task = client.SendAsync(request);
                if (!task.IsCompleted) throw new InvalidOperationException("Thread-local sample invalid");
                if (task.GetAwaiter().GetResult().StatusCode != 204 || !client.CanSend || source.Remaining != 0)
                    throw new InvalidDataException("Incomplete exchange");
            }

            for (int i = 0; i < 8; i++) Exchange();
            for (int trial = 1; trial <= 3; trial++)
            {
                long before = GC.GetAllocatedBytesForCurrentThread();
                for (int i = 0; i < rounds; i++) Exchange();
                long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
                Console.WriteLine($"{size},{(chunked ? "chunked" : "fixed")},{trial},{rounds},{bytes},{bytes / (double)rounds}");
            }
        }
    }
}
