using System.Buffers;
using System.Text;
using Http11;

// Keep the memory the public handler received, without making a defensive copy.
// Refill the input repeatedly before inspecting the first request again.
sealed class BodyLifetime(byte[] input, byte[] first, byte[] second) : TestConnection(input, 4096)
{
    readonly ServerOptions options = new() { MaxRequests = 2 };
    ReadOnlyMemory<byte> retained;
    int calls;

    ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
    {
        if (request.Method != "POST" || request.Path != "/body" ||
            !request.Body.Span.SequenceEqual(calls == 0 ? first : second))
            throw new InvalidDataException("Decoded payload changed");
        if (calls++ == 0) retained = request.Body;
        else if (!retained.Span.SequenceEqual(first))
            throw new InvalidDataException("The next request overwrote the first body");
        return ValueTask.FromResult(new HttpResponse(204));
    }

    void Run(int rounds)
    {
        RequestHandler handler = Handle;
        for (int i = 0; i < rounds; i++)
        {
            calls = 0;
            Reset();
            var task = HttpServer.ServeConnectionAsync(this, options, handler);
            if (!task.IsCompleted) throw new InvalidOperationException("Allocation probe requires inline I/O");
            task.GetAwaiter().GetResult();
            var replies = output.WrittenSpan;
            int split = replies.IndexOf("\r\n\r\n"u8);
            if (calls != 2 || !retained.Span.SequenceEqual(first) || split < 0 ||
                !replies.StartsWith("HTTP/1.1 204 "u8) || !replies[(split + 4)..].StartsWith("HTTP/1.1 204 "u8))
                throw new InvalidDataException("Expected two successful replies and a stable retained body");
        }
    }

    public static void Check()
    {
        // Both sides of the initial allocation, a full block, a partial
        // tail after several blocks and the fixed-length promotion point.
        foreach (int size in new[] { 3, 8191, 8192, 8193, 65536, 131071, 131072, 131073, 524307 })
        foreach (bool chunked in new[] { false, true })
        {
            byte[] a = new byte[size], b = new byte[size];
            for (int i = 0; i < size; i++)
            {
                a[i] = (byte)(i * 127 + (i >> 13));
                b[i] = (byte)~a[i];
            }
            var wire = new ArrayBufferWriter<byte>();
            foreach (var body in new[] { a, b })
            {
                wire.Write("POST /body HTTP/1.1\r\nHost: example.org\r\n"u8);
                if (chunked)
                {
                    wire.Write("Transfer-Encoding: chunked\r\n\r\n1\r\n"u8);
                    wire.Write(body.AsSpan(0, 1));
                    wire.Write(Encoding.ASCII.GetBytes($"\r\n{size - 1:x}\r\n"));
                    wire.Write(body.AsSpan(1));
                    wire.Write("\r\n0\r\n\r\n"u8);
                }
                else
                {
                    wire.Write(Encoding.ASCII.GetBytes($"Content-Length: {size}\r\n\r\n"));
                    wire.Write(body);
                }
            }
            using var probe = new BodyLifetime(wire.WrittenSpan.ToArray(), a, b);
            int rounds = size is 3 or 65536 ? 128 : 4;
            probe.Run(Math.Min(16, rounds));
            long before = GC.GetAllocatedBytesForCurrentThread();
            probe.Run(rounds);
            long allocated = GC.GetAllocatedBytesForCurrentThread() - before;
            Console.WriteLine($"Body {size} bytes, chunked={chunked}, {rounds * 2} requests, {allocated / (rounds * 2)} allocated bytes/request");
        }
    }
}
