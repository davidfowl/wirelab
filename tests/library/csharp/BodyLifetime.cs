using System.Buffers;
using System.Text;
using Http11;

// Keep the memory the public handler received, without making a defensive copy.
// Refill the input repeatedly before inspecting the first request again.
sealed class BodyLifetime(byte[] input, byte[] first, byte[] second) : Stream
{
    readonly ArrayBufferWriter<byte> output = new(512);
    readonly ServerOptions options = new() { MaxRequests = 2 };
    ReadOnlyMemory<byte> retained;
    int calls, cursor;

    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
    public override void Flush() { }
    public override int Read(byte[] buffer, int offset, int count) => Read(buffer.AsSpan(offset, count));
    public override void Write(byte[] buffer, int offset, int count) => output.Write(buffer.AsSpan(offset, count));

    public override int Read(Span<byte> buffer)
    {
        int count = Math.Min(input.Length - cursor, Math.Min(4096, buffer.Length));
        input.AsSpan(cursor, count).CopyTo(buffer);
        cursor += count;
        return count;
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        return new(Read(buffer.Span));
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        output.Write(buffer.Span);
        return ValueTask.CompletedTask;
    }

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
            calls = cursor = 0;
            output.ResetWrittenCount();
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
        const int rounds = 128;
        foreach (int size in new[] { 3, 65536 })
        foreach (bool chunked in new[] { false, true })
        {
            byte[] a = new byte[size], b = new byte[size];
            for (int i = 0; i < size; i++)
            {
                a[i] = (byte)(i * 127);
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
            probe.Run(16);
            long before = GC.GetAllocatedBytesForCurrentThread();
            probe.Run(rounds);
            long allocated = GC.GetAllocatedBytesForCurrentThread() - before;
            Console.WriteLine($"Body {size} bytes, chunked={chunked}, {rounds * 2} requests, {allocated / (rounds * 2)} allocated bytes/request");
        }
    }
}
