using System.Text;
using BenchmarkDotNet.Attributes;
using Http11;

[MemoryDiagnoser]
public class FieldNameBenchmarks
{
    readonly ServerOptions options = new() { MaxRequests = ScanInput.Batch };
    readonly HttpResponse response = new(200);
    FieldStream stream = null!;
    RequestHandler handler = null!;
    HttpField[] expected = null!;
    string method = null!;

    [Params("host", "connection-te", "common", "extensions", "chunked")]
    public string Workload { get; set; } = null!;

    [GlobalSetup]
    public void Setup()
    {
        // Match the count, name widths and values of the common and extension
        // fields so differences in message size don't skew the comparison.
        HttpField[] extra = Workload switch
        {
            "host" => [],
            "connection-te" => [new("Connection", "TE"), new("TE", "trailers")],
            "common" => [new("Accept", "*/*"), new("User-Agent", "bench/1"),
                new("Accept-Encoding", "gzip"), new("Accept-Language", "en")],
            "extensions" => [new("X-Acpt", "*/*"), new("X-User-Tag", "bench/1"),
                new("X-Data-Encoding", "gzip"), new("X-Data-Language", "en")],
            "chunked" => [new("Transfer-Encoding", "chunked")],
            _ => throw new ArgumentOutOfRangeException(nameof(Workload))
        };
        HttpField[] fields = [new("Host", "example.org"), .. extra];
        expected = fields.Select(f => new HttpField(f.Name.ToLowerInvariant(), f.Value)).ToArray();
        bool chunked = Workload == "chunked";
        method = chunked ? "POST" : "GET";
        string headers = string.Concat(fields.Select(f => $"{f.Name}: {f.Value}\r\n"));
        string body = chunked ? "0\r\n\r\n" : "";
        stream = new(Encoding.ASCII.GetBytes($"{method} / HTTP/1.1\r\n{headers}\r\n{body}"));
        handler = Handle;
        ServeConnection();
    }

    ValueTask<HttpResponse> Handle(HttpRequest message, CancellationToken token)
    {
        if (message.Method != method || message.Target != "/" || message.Authority != "example.org" ||
            message.Headers.Count != expected.Length || !message.Body.IsEmpty || message.Trailers.Count != 0)
            throw new InvalidDataException("Request");
        for (int i = 0; i < expected.Length; i++)
            if (message.Headers[i] != expected[i]) throw new InvalidDataException("Field name, order or value");
        return new(response);
    }

    [Benchmark(OperationsPerInvoke = ScanInput.Batch)]
    public void ServeConnection()
    {
        stream.Completed = 0;
        Task task = HttpServer.ServeConnectionAsync(stream, options, handler);
        if (!task.IsCompleted) throw new InvalidOperationException("Measurement crossed an async boundary");
        task.GetAwaiter().GetResult();
        if (stream.Completed != ScanInput.Batch) throw new InvalidDataException("Incomplete exchange");
    }

    [GlobalCleanup]
    public void Cleanup() => stream.Dispose();

    sealed class FieldStream(byte[] request) : ProbeStream
    {
        public int Completed;
        bool pending;

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            token.ThrowIfCancellationRequested();
            if (pending || Completed == ScanInput.Batch) throw new InvalidDataException("Unexpected read");
            request.CopyTo(buffer);
            pending = true;
            return new(request.Length);
        }

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
        {
            token.ThrowIfCancellationRequested();
            var fields = ResponseFields(buffer.Span, Completed + 1 == ScanInput.Batch);
            if (!pending || !fields.SequenceEqual("\r\nContent-Length: 0\r\n\r\n"u8))
                throw new InvalidDataException("Response");
            pending = false;
            Completed++;
            return ValueTask.CompletedTask;
        }
    }
}
