using System.Diagnostics;
using System.Text;
using Http11;

static class ClientProbe
{
    sealed class Peer(byte[] first, byte[] rest) : ProbeStream
    {
        bool ready, sent;

        public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
        {
            if (ready || !data.Span.EndsWith("\r\n\r\n"u8)) throw new InvalidDataException();
            ready = true;
            return ValueTask.CompletedTask;
        }

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            if (!ready) throw new InvalidDataException();
            var reply = sent ? rest : first;
            reply.CopyTo(buffer);
            ready = false;
            sent = true;
            return new(reply.Length);
        }
    }

    public static void Run()
    {
        Measure("fixed", "OK", null).GetAwaiter().GetResult();
        Measure("reason4096", new string('a', 4096), null).GetAwaiter().GetResult();
        foreach (int trailers in new[] { 0, 1, 4 })
            Measure($"chunked{trailers}", "OK", trailers).GetAwaiter().GetResult();
    }

    static async Task Measure(string name, string reason, int? trailers)
    {
        byte[] Reply(HttpField[] fields)
        {
            var head = $"HTTP/1.1 200 {reason}\r\nContent-Type: text/plain\r\n";
            var tail = string.Concat(fields.Select(f => $"X-Trace: {f.Value}\r\n"));
            return Encoding.ASCII.GetBytes(head + (trailers == null
                ? "Content-Length: 13\r\n\r\nhello, origin"
                : $"Transfer-Encoding: chunked\r\n\r\nd\r\nhello, origin\r\n0\r\n{tail}\r\n"));
        }

        HttpField[] Fields(string tag) => Enumerable.Range(0, trailers ?? 0)
            .Select(i => new HttpField("x-trace", $"{tag}-{i}")).ToArray();

        static void Check(IReadOnlyList<HttpField> actual, HttpField[] expected)
        {
            if (actual.Count != expected.Length) throw new InvalidDataException("Trailer count");
            for (int i = 0; i < expected.Length; i++)
                if (actual[i] != expected[i]) throw new InvalidDataException("Trailer order or value");
        }

        var first = Fields("kept");
        var rest = Fields("live");
        var request = new ClientRequest("GET", "/small");
        var framing = trailers == null ? new HttpField("content-length", "13") : new HttpField("transfer-encoding", "chunked");
        await using var client = new ClientConnection(new Peer(Reply(first), Reply(rest)), "example.org");
        IReadOnlyList<HttpField> Exchange(HttpField[] expected)
        {
            var pending = client.SendAsync(request);
            if (!pending.IsCompleted) throw new InvalidOperationException("Expected synchronous completion");
            var reply = pending.GetAwaiter().GetResult();
            if (reply.StatusCode != 200 || !client.CanSend || !reply.Body.Span.SequenceEqual("hello, origin"u8) ||
                reply.Headers.Count != 2 || reply.Headers[0] != new HttpField("content-type", "text/plain") ||
                reply.Headers[1] != framing) throw new InvalidDataException("Reply");
            Check(reply.Trailers, expected);
            return reply.Trailers;
        }

        // Retain the first section across replies with different values on the same connection.
        var kept = Exchange(first);
        for (int i = 1; i < 2048; i++) Exchange(rest);
        Check(kept, first);
        const int count = 16384;
        Meter.Wait("ready");
        long before = GC.GetAllocatedBytesForCurrentThread();
        long start = Stopwatch.GetTimestamp();
        for (int i = 0; i < count; i++) Exchange(rest);
        long elapsed = Stopwatch.GetTimestamp() - start;
        long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
        Meter.Wait("done");
        long ns = (long)(elapsed * (1_000_000_000.0 / Stopwatch.Frequency));
        Check(kept, first);
        Console.WriteLine($"client,{name},1,{count},{bytes},{ns}");
    }
}
