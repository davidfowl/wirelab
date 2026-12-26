using System.Diagnostics;
using System.Text;
using Http11;

static class UploadProbe
{
    sealed class Peer(byte[] expected) : ProbeStream
    {
        int offset;

        public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
        {
            if (!expected.AsSpan(offset).StartsWith(data.Span)) throw new InvalidDataException("Upload bytes");
            offset += data.Length;
            return ValueTask.CompletedTask;
        }

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            if (offset != expected.Length) throw new InvalidDataException("Incomplete upload");
            offset = 0;
            var reply = "HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"u8;
            reply.CopyTo(buffer.Span);
            return new(reply.Length);
        }
    }

    public static void Run()
    {
        Measure("fixed1024", 1024, false).GetAwaiter().GetResult();
        Measure("chunked8180", 8180, true).GetAwaiter().GetResult();
        Measure("chunked8181", 8181, true).GetAwaiter().GetResult();
    }

    static async Task Measure(string name, int size, bool chunked)
    {
        const string head = "POST /upload HTTP/1.1\r\nHost: example.org\r\n";
        var payload = new string(Enumerable.Range(0, size).Select(i => (char)('a' + i % 26)).ToArray());
        // 8,180 bytes fill the first frame. The next byte needs its own size line.
        var wire = chunked
            ? $"Transfer-Encoding: chunked\r\n\r\n1ff4\r\n{payload[..8180]}\r\n" +
              (size == 8180 ? "" : $"1\r\n{payload[8180]}\r\n") + "0\r\n\r\n"
            : $"Content-Length: 1024\r\n\r\n{payload}";
        using var source = new MemoryStream(Encoding.ASCII.GetBytes(payload), writable: false);
        var request = new ClientRequest("POST", "/upload") { Upload = new ClientUpload(source, chunked ? null : size) };
        var peer = new Peer(Encoding.ASCII.GetBytes(head + wire));
        await using var client = new ClientConnection(peer, "example.org", new ClientOptions { MaxRequestBodyBytes = size });
        void Exchange()
        {
            source.Position = 0;
            var pending = client.SendAsync(request);
            if (!pending.IsCompleted) throw new InvalidOperationException("Expected synchronous completion");
            var reply = pending.GetAwaiter().GetResult();
            if (source.Position != size || !client.CanSend || reply.StatusCode != 200 ||
                !reply.Body.Span.SequenceEqual("ok"u8) || reply.Trailers.Count != 0)
                throw new InvalidDataException("Upload result");
        }

        for (int i = 0; i < 2048; i++) Exchange();
        const int count = 16384;
        Meter.Wait("ready");
        long before = GC.GetAllocatedBytesForCurrentThread();
        long start = Stopwatch.GetTimestamp();
        for (int i = 0; i < count; i++) Exchange();
        long elapsed = Stopwatch.GetTimestamp() - start;
        long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
        Meter.Wait("done");
        long ns = (long)(elapsed * (1_000_000_000.0 / Stopwatch.Frequency));
        Console.WriteLine($"upload,{name},1,{count},{bytes},{ns}");
    }
}
