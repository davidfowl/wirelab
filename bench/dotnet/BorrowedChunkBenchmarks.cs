using BenchmarkDotNet.Attributes;
using Http11;

[MemoryDiagnoser]
public class BorrowedChunkBenchmarks
{
    const int Size = 1024;
    readonly ServerOptions options = new() { MaxRequests = ScanInput.Batch };
    readonly byte[] borrowed = new byte[Size];
    static readonly ResponseBodyWriter Generate = destination =>
    {
        destination.Fill((byte)'g');
        return destination.Length;
    };
    ChunkExchange stream = null!;
    RequestHandler handler = null!;

    [Params("borrowed", "generated", "mixed")]
    public string Workload { get; set; } = null!;

    [GlobalSetup]
    public void Setup()
    {
        // Keep response construction, delegates and expected bytes out of the measured path.
        borrowed.AsSpan().Fill((byte)'b');
        var response = Workload switch
        {
            "borrowed" => HttpResponse.Stream((body, _) => body.WriteAsync(borrowed)),
            "generated" => HttpResponse.Stream((body, _) => body.WriteAsync(Size, Generate)),
            "mixed" => HttpResponse.Stream(async (body, _) =>
            {
                await body.WriteAsync(borrowed);
                await body.WriteAsync(Size, Generate);
            }),
            _ => throw new ArgumentOutOfRangeException(nameof(Workload))
        };
        handler = (_, _) => new(response);
        byte[] first = new byte[Size], second = new byte[Workload == "mixed" ? Size : 0];
        first.AsSpan().Fill(Workload == "generated" ? (byte)'g' : (byte)'b');
        second.AsSpan().Fill((byte)'g');
        ReadOnlySpan<byte> next = second.Length > 0 ? "\r\n400\r\n"u8 : default;
        stream = new([.. "\r\nTransfer-Encoding: chunked\r\n\r\n400\r\n"u8, .. first, .. next, .. second, .. "\r\n0\r\n\r\n"u8]);
        ServeConnection();
    }

    // One operation is a complete GET, including parsing and checking the entire response.
    [Benchmark(OperationsPerInvoke = ScanInput.Batch)]
    public void ServeConnection() => stream.Run(options, handler);

    [GlobalCleanup]
    public void Cleanup() => stream.Dispose();

    sealed class ChunkExchange(byte[] expected) : ProbeStream
    {
        int completed, sent;
        bool pending;

        public void Run(ServerOptions options, RequestHandler handler)
        {
            completed = 0;
            Task task = HttpServer.ServeConnectionAsync(this, options, handler);
            if (!task.IsCompleted) throw new InvalidOperationException("Measurement crossed an async boundary");
            task.GetAwaiter().GetResult();
            if (pending || completed != ScanInput.Batch) throw new InvalidDataException("Incomplete exchange");
        }

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            token.ThrowIfCancellationRequested();
            if (pending || completed == ScanInput.Batch) throw new InvalidDataException("Unexpected read");
            ReadOnlySpan<byte> request = "GET / HTTP/1.1\r\nHost: example.org\r\n\r\n"u8;
            request.CopyTo(buffer.Span);
            pending = true;
            return new(request.Length);
        }

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
        {
            token.ThrowIfCancellationRequested();
            if (!pending) throw new InvalidDataException("Unexpected write");
            var bytes = buffer.Span;
            if (sent == 0) bytes = ResponseFields(bytes, completed + 1 == ScanInput.Batch);
            if (!expected.AsSpan(sent).StartsWith(bytes)) throw new InvalidDataException("Chunked response");
            sent += bytes.Length;
            if (sent == expected.Length)
            {
                sent = 0;
                pending = false;
                completed++;
            }
            return ValueTask.CompletedTask;
        }
    }
}
