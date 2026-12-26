using Http11;

static class Lease
{
    static readonly TimeSpan Watchdog = TimeSpan.FromSeconds(10);

    // Withhold EOF until the transport owns the chunk payload. Ignore
    // cancellation and report a successful write only when explicitly released.
    sealed class Peer() : TestConnection("POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 1\r\n\r\n"u8.ToArray())
    {
        public readonly TaskCompletionSource<int> Upload = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public CancellationToken WriteToken { get; private set; }
        public int Writes;
        public bool Released;

        public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token)
        {
            int count = Read(buffer.Span);
            return count == 0 ? new(Upload.Task) : new(count);
        }

        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token)
        {
            if (++Writes != 3)
            {
                await base.WriteAsync(bytes, token);
                return;
            }
            WriteToken = token;
            await Release.Task.WaitAsync(Watchdog);
            await base.WriteAsync(bytes, CancellationToken.None);
            Released = true;
        }

        public bool ExactPrefix => output.WrittenSpan.StartsWith("HTTP/1.1 200 OK\r\nDate: "u8)
            && output.WrittenSpan.EndsWith("\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc"u8);
    }

    public static async Task CheckAsync()
    {
        using var peer = new Peer();
        using var cancelWrite = new CancellationTokenSource();
        var cancelled = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var metrics = new ServerMetrics();
        var outcomes = Enum.GetValues<ExchangeOutcome>();
        Task? write = null;
        CancellationToken exchange = default;

        async Task Drain(HttpRequestBody input)
        {
            try { await input.DrainAsync(); }
            catch (IOException e) when (e.InnerException is EndOfStreamException)
            {
                cancelWrite.Cancel();
                cancelled.SetResult();
                throw;
            }
        }

        async ValueTask Transfer(HttpRequestBody input, HttpResponseBody output, CancellationToken token)
        {
            exchange = token;
            var read = Drain(input);
            write = output.WriteAsync("abc"u8.ToArray(), cancelWrite.Token).AsTask();
            await Task.WhenAll(read, write);
        }

        var session = HttpServer.ServeConnectionAsync(peer, new() { Metrics = metrics },
            (_, _, _) => ValueTask.FromResult(HttpResponse.Duplex(Transfer)));
        if (peer.Writes != 3 || write is not { IsCompleted: false } || peer.WriteToken.IsCancellationRequested)
            throw new InvalidDataException("Expected a pending chunk write before EOF");
        peer.Upload.SetResult(0);
        await cancelled.Task.WaitAsync(Watchdog);
        if (!peer.WriteToken.IsCancellationRequested || exchange.IsCancellationRequested ||
            write.IsCompleted || session.IsCompleted || outcomes.Any(o => metrics[o] != 0))
            throw new InvalidDataException("Expected only the write to be cancelled, with its lease still held");

        peer.Release.SetResult();
        try { await session.WaitAsync(Watchdog); }
        catch (IOException e) when (e.InnerException is EndOfStreamException) { }
        if (!session.IsFaulted || !write.IsCompleted || !peer.Released || peer.Writes != 3 || !peer.ExactPrefix ||
            outcomes.Any(o => metrics[o] != (o == ExchangeOutcome.Rejected ? 1 : 0)))
            throw new InvalidDataException("Expected one rejection after release and no further framing");
        Console.WriteLine("Duplex EOF cancelled only the write and waited for release before rejection.");
    }
}
