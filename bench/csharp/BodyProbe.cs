using System.Text;
using Http11;

// Each request changes the fill byte. The preallocated array is private to
// this serial connection and reused only after the previous write finishes.
sealed class BodyProbe(int size) : ProbeStream
{
    const int Batch = 64, Rounds = 128;
    readonly byte[] framing = Encoding.ASCII.GetBytes($"\r\nContent-Length: {size}\r\n\r\n");
    int completed, writes;
    bool pendingBody;

    public static void Run()
    {
        Console.WriteLine("body_bytes,strategy,requests,allocated_bytes,writes");
        foreach (int length in new[] { 3, 65536 })
        foreach (string strategy in new[] { "new", "preallocated", "writer", "stream" })
        {
            using var stream = new BodyProbe(length);
            stream.Measure(strategy);
        }
    }

    void Measure(string strategy)
    {
        var options = new ServerOptions { MaxRequests = Batch };
        var reusable = new byte[size];
        ResponseBodyWriter fill = destination =>
        {
            if (destination.Length != size) throw new InvalidDataException("Writer capacity");
            destination.Fill((byte)(completed + 1));
            return size;
        };
        AsyncResponseBodyWriter produce = (body, _) => body.WriteAsync(size, fill);
        RequestHandler handler = (request, _) =>
        {
            if (request.Method != "GET" || request.Path != "/") throw new InvalidDataException("Request");
            if (strategy == "stream") return new(HttpResponse.Stream(produce, size));
            if (strategy == "writer") return new(HttpResponse.Write(size, fill));
            var bytes = strategy == "new" ? new byte[size] : reusable;
            fill(bytes);
            return new(new HttpResponse(200, bytes));
        };

        void Repeat(int connections)
        {
            for (int i = 0; i < connections; i++)
            {
                completed = 0;
                var task = HttpServer.ServeConnectionAsync(this, options, handler);
                if (!task.IsCompleted) throw new InvalidOperationException("Measurement crossed an async boundary");
                task.GetAwaiter().GetResult();
                if (completed != Batch || pendingBody) throw new InvalidDataException("Incomplete response");
            }
        }

        Repeat(32);
        writes = 0;
        long start = GC.GetAllocatedBytesForCurrentThread();
        Repeat(Rounds);
        long allocated = GC.GetAllocatedBytesForCurrentThread() - start;
        Console.WriteLine($"{size},{strategy},{Rounds * Batch},{allocated},{writes}");
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        var request = "GET / HTTP/1.1\r\nHost: example.org\r\n\r\n"u8;
        request.CopyTo(buffer.Span);
        return new(request.Length);
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        writes++;
        var data = buffer.Span;
        if (!pendingBody)
        {
            data = ResponseFields(data, completed + 1 == Batch);
            if (!data.StartsWith(framing)) throw new InvalidDataException("Content-Length");
            data = data[framing.Length..];
            if (data.IsEmpty)
            {
                pendingBody = true;
                return ValueTask.CompletedTask;
            }
        }
        if (data.Length != size || data.ContainsAnyExcept((byte)(completed + 1)))
            throw new InvalidDataException("Body");
        completed++;
        pendingBody = false;
        return ValueTask.CompletedTask;
    }
}
