using Http11;

static class RetirementChecks
{
    enum Stop { None, Write, Flush, PartialHead, FinalHead }
    enum CleanupMode { Succeed, Throw, Pending }

    // Deliberately let an operation report success after the linked token
    // fires. Count even calls that would immediately throw for cancellation.
    sealed class Peer(byte[] input, CleanupMode close, Stop stop = Stop.None) : TestConnection(input)
    {
        public readonly CancellationTokenSource Caller = new();
        public readonly IOException Cleanup = new("close failed");
        public readonly TaskCompletionSource Closing = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public Exception WriteFailure;
        public int Writes, Flushes, Reads, Disposals;

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
        {
            Writes++;
            if (WriteFailure != null) throw WriteFailure;
            if (stop == Stop.Write) Caller.Cancel();
            return base.WriteAsync(bytes, CancellationToken.None);
        }

        public override Task FlushAsync(CancellationToken token)
        {
            Flushes++;
            if (stop == Stop.Flush) Caller.Cancel();
            return Task.CompletedTask;
        }

        public override ValueTask<int> ReadAsync(Memory<byte> bytes, CancellationToken token = default)
        {
            Reads++;
            if (stop is Stop.FinalHead or Stop.PartialHead) Caller.Cancel();
            if (stop == Stop.PartialHead && Reads == 1) bytes = bytes[..1];
            return new(Read(bytes.Span));
        }

        public override ValueTask DisposeAsync()
        {
            Disposals++;
            Closing.TrySetResult();
            return close switch
            {
                CleanupMode.Throw => throw Cleanup,
                CleanupMode.Pending => new(Release.Task),
                _ => default
            };
        }
    }

    static readonly ClientRequest Get = new("GET", "/");
    static readonly byte[] Final = "HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n"u8.ToArray();
    static readonly byte[] Tunnel = "HTTP/1.1 200 OK\r\n\r\nopaque"u8.ToArray();
    static readonly byte[] Upgrade = "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: demo\r\n\r\nopaque"u8.ToArray();
    static readonly TimeSpan Guard = TimeSpan.FromSeconds(5);

    static async Task Retired(Peer peer, ClientConnection client, Exception expected)
    {
        if (client.CanSend || client.RetirementError != expected)
            throw new Exception("Lost retirement state or cleanup error");
        int writes = peer.Writes;
        try { await client.SendAsync(Get); throw new Exception("Accepted a successor"); }
        catch (InvalidOperationException) { }
        await client.DisposeAsync();
        if (peer.Disposals != 1 || peer.Writes != writes) throw new Exception("Reentered transport");
    }

    static async Task Failure(string mode, CleanupMode close)
    {
        var peer = new Peer(Final, close);
        var primary = new IOException("original error");
        if (mode == "write") peer.WriteFailure = primary;
        var client = new ClientConnection(peer, "test:80");
        int callbacks = 0;
        async Task Run()
        {
            switch (mode)
            {
                case "write": await client.SendAsync(Get); break;
                case "success":
                    if ((await client.SendAsync(Get)).StatusCode != 204) throw new Exception("Lost final");
                    break;
                case "callback":
                    await client.PipelineAsync([Get], (_, _) => { callbacks++; throw primary; });
                    break;
                case "short":
                    await client.PipelineAsync([Get, Get], (_, _) => { callbacks++; return default; });
                    break;
                case "refusal": await client.UpgradeAsync("/", "demo"); break;
                default: throw new ArgumentException(mode);
            }
        }

        Task task = Run();
        if (close == CleanupMode.Pending)
        {
            await peer.Closing.Task.WaitAsync(Guard);
            if (task.IsCompleted) throw new Exception("Published before disposal finished");
            await Retired(peer, client, null);
            peer.Release.SetException(peer.Cleanup);
        }
        try
        {
            await task.WaitAsync(Guard);
            if (mode != "success") throw new Exception("Lost primary failure");
        }
        catch (IOException e) when (e == primary && mode is "write" or "callback") { }
        catch (EndOfStreamException) when (mode == "short") { }
        catch (InvalidDataException) when (mode == "refusal") { }
        if (callbacks != (mode is "callback" or "short" ? 1 : 0)) throw new Exception("Changed callback count");
        await Retired(peer, client, close == CleanupMode.Succeed ? null : peer.Cleanup);
    }

    static async Task Cancel(string mode, Stop stop)
    {
        var peer = new Peer(mode == "upgrade" ? Upgrade : mode == "connect" ? Tunnel : Final, CleanupMode.Throw, stop);
        var client = new ClientConnection(peer, "test:80");
        var token = peer.Caller.Token;
        try
        {
            switch (mode)
            {
                case "upgrade": await client.UpgradeAsync("/", "demo", token); break;
                case "connect": await client.OpenTunnelAsync(token); break;
                case "single": await client.SendAsync(Get, token); break;
                case "pipeline": await client.PipelineAsync([Get], (_, _) => throw new Exception("Published"), token); break;
            }
            throw new Exception("Reported success after cancellation");
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        if (peer.Writes != 1 || peer.Flushes != (stop == Stop.Write ? 0 : 1)
            || peer.Reads != (stop is Stop.FinalHead or Stop.PartialHead ? 1 : 0))
            throw new Exception($"Extra I/O after {mode} {stop}");
        await Retired(peer, client, peer.Cleanup);
    }

    static async Task Explicit(bool transfer)
    {
        var peer = new Peer(Tunnel, CleanupMode.Throw);
        var client = new ClientConnection(peer, "test:80");
        IAsyncDisposable owner = client;
        if (transfer)
        {
            owner = await client.OpenTunnelAsync();
            await client.DisposeAsync();
            if (peer.Disposals != 0) throw new Exception("HTTP disposed the transferred stream");
        }
        try { await owner.DisposeAsync(); throw new Exception("Lost explicit close error"); }
        catch (IOException e) when (e == peer.Cleanup) { }
        await owner.DisposeAsync();
        await Retired(peer, client, null);
    }

    public static async Task Check()
    {
        foreach (var close in Enum.GetValues<CleanupMode>())
            foreach (string mode in new[] { "write", "callback", "short", "refusal", "success" })
                await Failure(mode, close);
        foreach (string mode in new[] { "connect", "upgrade", "single", "pipeline" })
            foreach (var stop in new[] { Stop.Write, Stop.Flush, Stop.PartialHead, Stop.FinalHead })
                await Cancel(mode, stop);
        await Explicit(false);
        await Explicit(true);
        Console.WriteLine("15 retirement, 16 cancellation and 2 explicit disposal checks passed.");
    }
}
