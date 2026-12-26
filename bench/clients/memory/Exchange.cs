using Http11;
using System.Text;

// A single write makes exactly one reply available. Use a real ClientConnection
// but synchronously complete the I/O so each exchange stays on this thread.
sealed class Peer(string field, bool chunked) : ProbeStream
{
    readonly byte[] reply = Encoding.ASCII.GetBytes(
        $"HTTP/1.1 200 OK\r\n{field}: text/plain\r\n" +
        (chunked ? "Transfer-Encoding: chunked\r\n\r\nd\r\nhello, origin\r\n0\r\n\r\n" :
                   "Content-Length: 13\r\n\r\nhello, origin"));
    bool ready;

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
        ready = false;
        reply.CopyTo(buffer);
        return ValueTask.FromResult(reply.Length);
    }
}

static class Program
{
    static async Task Main(string[] args)
    {
        var field = args[0];
        var lower = field.ToLowerInvariant();
        var request = new ClientRequest("GET", "/small");
        await using var client = new ClientConnection(new Peer(field, args[1] == "chunked"), "example.org");
        void Exchange()
        {
            var pending = client.SendAsync(request);
            if (!pending.IsCompleted) throw new InvalidOperationException("Expected synchronous completion");
            var reply = pending.GetAwaiter().GetResult();
            if (reply.StatusCode != 200 || !client.CanSend || !reply.Body.Span.SequenceEqual("hello, origin"u8) ||
                reply.Headers.Count != 2 || reply.Headers[0].Name != lower || reply.Headers[0].Value != "text/plain")
                throw new InvalidDataException();
        }
        for (int i = 0; i < 4096; i++) Exchange();
        Console.WriteLine("ready");
        if (Console.ReadLine() == null) throw new EndOfStreamException();
        long before = GC.GetAllocatedBytesForCurrentThread();
        for (int i = 0; i < 65536; i++) Exchange();
        Console.WriteLine(GC.GetAllocatedBytesForCurrentThread() - before);
        if (Console.ReadLine() == null) throw new EndOfStreamException();
    }
}
