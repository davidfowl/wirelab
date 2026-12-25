using System.Text;
using BenchmarkDotNet.Attributes;
using Http11;

[MemoryDiagnoser]
public class TrailerBenchmarks
{
    readonly ServerOptions options = new() { MaxRequests = ScanInput.Batch };
    TrailerExchange stream = null!;
    RequestHandler handler = null!;

    [Params("none", "one", "mixed", "omitted", "distinct-32", "long-name")]
    public string Workload { get; set; } = null!;

    [GlobalSetup]
    public void Setup()
    {
        // Reuse the application response so constructing fields doesn't hide
        // the cost of validating and serializing them on every exchange.
        var response = new HttpResponse(200, "abc"u8.ToArray());
        switch (Workload)
        {
            case "none":
                break;
            case "one":
                response.Trailers.Add(new("X-End", "done"));
                break;
            case "mixed":
            case "omitted":
                response.Trailers.Add(new("X-End", "first"));
                response.Trailers.Add(new("Server-Timing", "db;dur=3"));
                response.Trailers.Add(new("x-END", "second"));
                response.Trailers.Add(new("Content-Digest", "sha-256=:YWJj:"));
                response.Trailers.Add(new("SERVER-TIMING", "app;dur=8"));
                response.Trailers.Add(new("Repr-Digest", "sha-256=:YWJj:"));
                break;
            case "distinct-32":
                for (int i = 0; i < 32; i++) response.Trailers.Add(new($"X-Field-{i}", "done"));
                break;
            case "long-name":
                response.Trailers.Add(new("X-" + new string('a', 4094), "done"));
                break;
            default:
                throw new ArgumentOutOfRangeException(nameof(Workload));
        }
        stream = new(response, offer: Workload != "omitted");
        handler = stream.Handle;
        stream.Run(options, handler);
    }

    [Benchmark(OperationsPerInvoke = ScanInput.Batch)]
    public void ServeConnection() => stream.Run(options, handler);

    [GlobalCleanup]
    public void Cleanup() => stream.Dispose();
}

sealed class TrailerExchange : ProbeStream
{
    readonly HttpResponse response;
    readonly byte[] request, expected;
    int completed, sent;
    bool pending;

    public TrailerExchange(HttpResponse response, bool offer)
    {
        this.response = response;
        request = offer
            ? "GET / HTTP/1.1\r\nHost: example.org\r\nConnection: TE\r\nTE: trailers\r\n\r\n"u8.ToArray()
            : "GET / HTTP/1.1\r\nHost: example.org\r\n\r\n"u8.ToArray();
        if (!offer || response.Trailers.Count == 0)
        {
            expected = "\r\nContent-Length: 3\r\n\r\nabc"u8.ToArray();
            return;
        }

        // RFC 9110 §§6.5, 6.6.2. Declare each name once in first-seen
        // spelling. The trailer section itself retains every occurrence.
        var names = response.Trailers.Select(f => f.Name).Distinct(StringComparer.OrdinalIgnoreCase);
        var fields = response.Trailers.Select(f => $"{f.Name}: {f.Value}\r\n");
        expected = Encoding.ASCII.GetBytes("\r\nTransfer-Encoding: chunked\r\nTrailer: " +
            string.Join(", ", names) + "\r\n\r\n3\r\nabc\r\n0\r\n" + string.Concat(fields) + "\r\n");
    }

    public void Run(ServerOptions options, RequestHandler handler)
    {
        completed = 0;
        Task task = HttpServer.ServeConnectionAsync(this, options, handler);
        if (!task.IsCompleted) throw new InvalidOperationException("Measurement crossed an async boundary");
        task.GetAwaiter().GetResult();
        if (pending || sent != 0 || completed != ScanInput.Batch) throw new InvalidDataException("Incomplete exchange");
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        if (pending || completed == ScanInput.Batch) throw new InvalidDataException("Unexpected read");
        request.CopyTo(buffer);
        pending = true;
        return new(request.Length);
    }

    public ValueTask<HttpResponse> Handle(HttpRequest message, CancellationToken token)
    {
        if (!pending || message.Method != "GET" || message.Target != "/" || message.Authority != "example.org" ||
            !message.Body.IsEmpty || message.Trailers.Count != 0) throw new InvalidDataException("Request");
        return new(response);
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        if (!pending) throw new InvalidDataException("Unexpected write");
        var bytes = buffer.Span;
        if (sent == 0) bytes = ResponseFields(bytes, completed + 1 == ScanInput.Batch);
        if (!expected.AsSpan(sent).StartsWith(bytes)) throw new InvalidDataException("Response bytes");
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
