using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

foreach (var mode in new[] { "abandon", "cancel", "cancel-task", "await" })
    await Check(mode);

static async Task Check(string mode)
{
    const int length = 16 * 1024 * 1024;
    using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
    using var stop = new CancellationTokenSource();
    using var listener = new TcpListener(IPAddress.Loopback, 0);
    listener.Start();
    using var client = new TcpClient { NoDelay = true, ReceiveBufferSize = 32768 };
    var metrics = new ServerMetrics();
    var options = new ServerOptions
    {
        MaxConnections = 1, Metrics = metrics,
        WriteTimeout = TimeSpan.FromSeconds(1), ShutdownTimeout = TimeSpan.FromSeconds(2)
    };
    var started = new TaskCompletionSource<(Task Write, CancellationToken Deadline)>(
        TaskCreationOptions.RunContinuationsAsynchronously);
    int calls = 0;

    ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken _)
    {
        if (Interlocked.Increment(ref calls) != 1 || request.Path != "/first")
            throw new InvalidDataException("Unexpected dispatch");
        return ValueTask.FromResult(HttpResponse.Stream((body, token) =>
        {
            var write = body.WriteAsync(length, bytes => { bytes.Fill((byte)'x'); return length; }).AsTask();
            if (write.IsCompleted || token.IsCancellationRequested)
                throw new InvalidDataException("Inconclusive: no pending write before deadline");
            started.SetResult((write, token));
            return mode switch
            {
                "abandon" => ValueTask.CompletedTask,
                "cancel" => throw new OperationCanceledException("Producer stopped"),
                "cancel-task" => ValueTask.FromCanceled(new CancellationToken(true)),
                _ => new ValueTask(write)
            };
        }, length));
    }

    var server = HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token);
    try
    {
        await client.ConnectAsync((IPEndPoint)listener.LocalEndpoint, limit.Token);
        using var stream = client.GetStream();
        await stream.WriteAsync("GET /first HTTP/1.1\r\nHost: a\r\n\r\nGET /next HTTP/1.1\r\nHost: a\r\n\r\n"u8.ToArray(),
                                limit.Token);
        // Withhold all reads until the real transport observes the write deadline.
        var (write, deadline) = await started.Task.WaitAsync(limit.Token);
        try
        {
            await write.WaitAsync(limit.Token);
            throw new InvalidDataException("Inconclusive: kernel accepted the entire response");
        }
        catch (OperationCanceledException) when (deadline.IsCancellationRequested && !limit.IsCancellationRequested) { }

        using var reader = new StreamReader(stream, Encoding.ASCII, false, 8192, leaveOpen: true);
        if (await reader.ReadLineAsync(limit.Token) != "HTTP/1.1 200 OK" ||
            await reader.ReadLineAsync(limit.Token) is not { Length: 35 } date || !date.StartsWith("Date: ") ||
            await reader.ReadLineAsync(limit.Token) != $"Content-Length: {length}" ||
            await reader.ReadLineAsync(limit.Token) != "")
            throw new InvalidDataException("Unexpected committed response");
        var block = new char[8192];
        int bytes = 0;
        while (await reader.ReadAsync(block, limit.Token) is int count && count > 0)
        {
            if (block.AsSpan(0, count).ContainsAnyExcept('x'))
                throw new InvalidDataException("Corrupt prefix or second response");
            bytes += count;
        }
        if (bytes is <= 0 or >= length) throw new InvalidDataException($"Unexpected prefix length {bytes}");
        stop.Cancel();
        if (await server.WaitAsync(limit.Token) != ShutdownResult.Drained || calls != 1)
            throw new InvalidDataException("Failed to drain or dispatched successor");
        var expected = mode == "await" ? ExchangeOutcome.ResponseTimeout : ExchangeOutcome.ApplicationFailed;
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            if (metrics[outcome] != (outcome == expected ? 1 : 0))
                throw new InvalidDataException($"{mode}: {outcome}={metrics[outcome]}, expected only {expected}");
        Console.WriteLine($"{mode}: {expected}, {bytes} prefix bytes, EOF, one dispatch");
    }
    finally { stop.Cancel(); }
}
