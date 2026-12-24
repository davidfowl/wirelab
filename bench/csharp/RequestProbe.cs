using Http11;
using System.Diagnostics;
using System.Text;

// Same input and successful response on both public server paths. The
// handler scans every decoded byte. One reusable destination per peer.
sealed class RequestProbe : ProbeStream
{
    readonly byte[] input;
    readonly byte[] destination = new byte[8192];
    readonly int size;
    int cursor, replies;

    RequestProbe(int size, bool chunks)
    {
        this.size = size;
        string fields = chunks ? $"Transfer-Encoding: chunked\r\n\r\n{size:x}\r\n" :
            $"Content-Length: {size}\r\n\r\n";
        var prefix = Encoding.ASCII.GetBytes("POST / HTTP/1.1\r\nHost: example.org\r\n" + fields);
        ReadOnlySpan<byte> suffix = chunks ? "\r\n0\r\n\r\n"u8 : default;
        input = new byte[prefix.Length + size + suffix.Length];
        prefix.CopyTo(input, 0);
        input.AsSpan(prefix.Length, size).Fill(97);
        suffix.CopyTo(input.AsSpan(prefix.Length + size));
    }

    public override ValueTask<int> ReadAsync(Memory<byte> data, CancellationToken token = default)
    {
        int n = Math.Min(data.Length, input.Length - cursor);
        input.AsMemory(cursor, n).CopyTo(data);
        cursor += n;
        return ValueTask.FromResult(n);
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        if (cursor != input.Length || ++replies != 1 ||
            !ResponseFields(buffer.Span, true).SequenceEqual("\r\nContent-Length: 0\r\n\r\n"u8))
            throw new InvalidDataException("Unexpected response");
        return ValueTask.CompletedTask;
    }

    ValueTask<HttpResponse> Buffered(HttpRequest request, CancellationToken token)
    {
        if (request.Body.Length != size || request.Body.Span.ContainsAnyExcept((byte)97))
            throw new InvalidDataException();
        return ValueTask.FromResult(new HttpResponse(200));
    }

    async ValueTask<HttpResponse> Read(HttpRequest request, HttpRequestBody body, CancellationToken token)
    {
        int n, count = 0;
        while ((n = await body.ReadAsync(destination)) != 0)
        {
            if (destination.AsSpan(0, n).ContainsAnyExcept((byte)97)) throw new InvalidDataException();
            count += n;
        }
        if (count != size || !body.IsComplete) throw new InvalidDataException();
        return new HttpResponse(200);
    }

    internal static void Run()
    {
        using var process = Process.GetCurrentProcess();
        var options = new ServerOptions { MaxRequests = 1 };
        Console.WriteLine("bytes,framing,trial,mode,requests,managed_bytes,cpu_ticks,wall_ticks");
        foreach (int size in new[] { 65536, 1048576 })
        foreach (bool chunks in new[] { false, true })
        {
            using var peer = new RequestProbe(size, chunks);
            RequestHandler buffered = peer.Buffered;
            StreamingRequestHandler reader = peer.Read;
            void Sample(bool pull, int rounds)
            {
                for (int i = 0; i < rounds; i++)
                {
                    peer.cursor = peer.replies = 0;
                    var task = pull ? HttpServer.ServeConnectionAsync(peer, options, reader) :
                        HttpServer.ServeConnectionAsync(peer, options, buffered);
                    if (!task.IsCompleted) throw new InvalidOperationException("Non-inline exchange");
                    task.GetAwaiter().GetResult();
                    if (peer.replies != 1) throw new InvalidDataException();
                }
            }
            Sample(false, 16);
            Sample(true, 16);
            int rounds = 256 * 1024 * 1024 / size;
            for (int trial = 1; trial <= 5; trial++)
            for (int index = 0; index < 2; index++)
            {
                bool pull = (trial + index) % 2 == 0;
                var cpu = process.TotalProcessorTime;
                long started = Stopwatch.GetTimestamp();
                long before = GC.GetAllocatedBytesForCurrentThread();
                Sample(pull, rounds);
                long total = GC.GetAllocatedBytesForCurrentThread() - before;
                TimeSpan elapsed = Stopwatch.GetElapsedTime(started);
                cpu = process.TotalProcessorTime - cpu;
                Console.WriteLine($"{size},{(chunks ? "chunked" : "fixed")},{trial},{(pull ? "reader" : "buffered")},{rounds},{total},{cpu.Ticks},{elapsed.Ticks}");
            }
        }
    }
}
