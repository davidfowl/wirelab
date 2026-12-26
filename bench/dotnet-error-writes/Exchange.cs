using System.Buffers.Text;
using Http11;

// One request per connection. The benchmark checks bytes in-place and
// requires synchronous completion. Only the separate ownership check blocks.
internal sealed class Exchange : Stream
{
    public static string[] Cases => ["success", "handler", "hints", "staged", "rejection", "get505", "head505"];

    readonly ServerOptions options = new();
    readonly RequestHandler handler;
    readonly HttpResponse success = new(200);
    readonly HttpResponse hint, staged;
    readonly byte[] request;
    readonly string scenario;
    readonly int status;
    int reads, calls, writes, flushes, continuations, generated;
    TaskCompletionSource? gate;
    bool held;
    CancellationToken writeToken;

    public Exchange(string scenario)
    {
        this.scenario = scenario;
        handler = Handle;
        hint = HttpResponse.EarlyHints("</style.css>; rel=preload", AfterHint);
        staged = HttpResponse.Write(1, destination =>
        {
            // The 200 head is staged but no bytes have been committed.
            generated++;
            destination[0] = 42;
            throw new InvalidOperationException("Writer failed");
        });
        status = scenario switch
        {
            "success" => 200,
            "handler" or "hints" or "staged" => 500,
            "rejection" => 400,
            "get505" or "head505" => 505,
            _ => throw new ArgumentException(nameof(scenario))
        };
        request = scenario switch
        {
            "rejection" => "GET / HTTP/1.1\r\n\r\n"u8.ToArray(),
            "get505" => "GET / HTTP/2.0\r\nHost: example.org\r\n\r\n"u8.ToArray(),
            "head505" => "HEAD / HTTP/2.0\r\nHost: example.org\r\n\r\n"u8.ToArray(),
            _ => "GET / HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n\r\n"u8.ToArray()
        };
    }

    Task Start(TaskCompletionSource? delay, CancellationToken token = default)
    {
        reads = calls = writes = flushes = continuations = generated = 0;
        held = false;
        gate = delay;
        return HttpServer.ServeConnectionAsync(this, options, handler, token);
    }

    void CheckCounts()
    {
        int hints = scenario == "hints" ? 1 : 0;
        if (reads != 1 || calls != (status is 200 or 500 ? 1 : 0) ||
            writes != 1 + hints || flushes != hints || continuations != hints ||
            generated != (scenario == "staged" ? 1 : 0))
            throw new InvalidOperationException($"Unexpected {scenario} exchange");
    }

    public void Run()
    {
        Task task = Start(null);
        if (!task.IsCompleted) throw new InvalidOperationException("Unexpected suspension");
        task.GetAwaiter().GetResult();
        CheckCounts();
    }

    public async Task CheckDelayedAsync()
    {
        var delay = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        Task task = Start(delay);
        bool pending = held && !task.IsCompleted;
        delay.SetResult();
        await task;
        if (!pending || held) throw new InvalidOperationException("Server did not await the final write");
        CheckCounts();
    }

    public async Task CheckFailedWriteAsync(bool cancel)
    {
        using var stop = new CancellationTokenSource();
        var delay = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var failure = new IOException("Injected transport error");
        Task task = Start(delay, stop.Token);
        if (!held || task.IsCompleted) throw new InvalidOperationException("Write was not pending");
        if (cancel) stop.Cancel();
        await Task.Yield();
        if (cancel && !writeToken.IsCancellationRequested)
            throw new InvalidOperationException("Cancellation did not reach the write");
        if (!held || task.IsCompleted) throw new InvalidOperationException("Released before transport completion");

        if (cancel) delay.SetCanceled(writeToken);
        else delay.SetException(failure);
        try
        {
            await task;
            throw new InvalidOperationException("Write failure was lost");
        }
        catch (OperationCanceledException) when (cancel) { }
        catch (IOException ex) when (!cancel && ReferenceEquals(ex, failure)) { }
        if (held) throw new InvalidOperationException("Write still pending");
        CheckCounts();
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        if (++reads != 1) throw new InvalidOperationException("Unexpected read");
        request.CopyTo(buffer.Span);
        return new(request.Length);
    }

    ValueTask<HttpResponse> Handle(HttpRequest message, CancellationToken token)
    {
        calls++;
        if (scenario == "handler") throw new InvalidOperationException("Handler failed");
        return new(scenario switch { "hints" => hint, "staged" => staged, _ => success });
    }

    ValueTask<HttpResponse> AfterHint(CancellationToken token)
    {
        continuations++;
        if (flushes != 1) return new(success); // Make a missing flush visible on the wire.
        throw new InvalidOperationException("Continuation failed");
    }

    public override Task FlushAsync(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (writes != 1 || scenario != "hints") throw new InvalidOperationException("Unexpected flush");
        flushes++;
        return Task.CompletedTask;
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        if (++writes == 1 && scenario == "hints")
        {
            if (!buffer.Span.SequenceEqual("HTTP/1.1 103 Early Hints\r\nLink: </style.css>; rel=preload\r\n\r\n"u8))
                throw new InvalidOperationException("Incorrect early hints");
            return ValueTask.CompletedTask;
        }
        CheckFinal(buffer.Span);
        return gate is null ? ValueTask.CompletedTask : Hold(buffer, gate.Task, token);
    }

    async ValueTask Hold(ReadOnlyMemory<byte> buffer, Task release, CancellationToken token)
    {
        byte[] snapshot = buffer.ToArray();
        writeToken = token;
        held = true;
        try { await release; }
        finally
        {
            if (!buffer.Span.SequenceEqual(snapshot))
                throw new InvalidOperationException($"Response changed during suspended write for {scenario}");
            held = false;
        }
    }

    void CheckFinal(ReadOnlySpan<byte> bytes)
    {
        ReadOnlySpan<byte> prefix = status switch
        {
            200 => "HTTP/1.1 200 OK\r\nDate: "u8,
            400 => "HTTP/1.1 400 \r\nDate: "u8,
            500 => "HTTP/1.1 500 \r\nDate: "u8,
            _ => "HTTP/1.1 505 \r\nDate: "u8
        };
        if (!bytes.StartsWith(prefix) ||
            !Utf8Parser.TryParse(bytes[prefix.Length..], out DateTimeOffset _, out int n, 'R') || n != 29)
            throw new InvalidOperationException($"Incorrect status or Date for {scenario}");

        // RFC 9110 §9.3.2. HEAD preserves the GET length but sends no body.
        ReadOnlySpan<byte> suffix = scenario switch
        {
            "get505" => "\r\nConnection: close\r\nContent-Type: text/plain\r\nContent-Length: 18\r\n\r\nHTTP/1.1 required\n"u8,
            "head505" => "\r\nConnection: close\r\nContent-Type: text/plain\r\nContent-Length: 18\r\n\r\n"u8,
            _ => "\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"u8
        };
        if (!bytes[(prefix.Length + n)..].SequenceEqual(suffix))
            throw new InvalidOperationException($"Incorrect fields or content for {scenario}");
    }

    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override void Flush() => throw new NotSupportedException();
    public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
}
