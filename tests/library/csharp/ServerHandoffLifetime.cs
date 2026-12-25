using Http11;

sealed class ServerHandoffLifetime(byte[] bytes) : TestConnection(bytes)
{
    static readonly byte[] Tunnel = "CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\n\r\n"u8.ToArray();
    static readonly byte[] Upgrade = "GET / HTTP/1.1\r\nHost: example.org\r\nConnection: Upgrade\r\nUpgrade: Chat\r\n\r\n"u8.ToArray();
    static readonly ServerOptions Options = new() { TunnelAuthority = "example.org:443", UpgradeProtocol = "chat" };
    static readonly TimeSpan Limit = TimeSpan.FromSeconds(10);
    readonly TaskCompletionSource release = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly TaskCompletionSource cancelled = new(TaskCreationOptions.RunContinuationsAsynchronously);
    bool pause, disposed;

    protected override void Dispose(bool disposing)
    {
        disposed |= disposing;
        base.Dispose(disposing);
    }

    public override async ValueTask<int> ReadAsync(Memory<byte> memory, CancellationToken token = default)
    {
        if (!pause) return await base.ReadAsync(memory, token);
        using var signal = token.Register(() => cancelled.TrySetResult());
        await release.Task;
        token.ThrowIfCancellationRequested();
        return 0;
    }

    static async Task WithPendingRead(bool abandon)
    {
        using var transport = new ServerHandoffLifetime(Tunnel);
        ServerHandoff saved = null;
        Task<int> read = null;
        var options = abandon ? Options : Options with { HandoffTimeout = TimeSpan.FromMilliseconds(250) };
        var run = HttpServer.ServeConnectionAsync(transport, options, (_, _) =>
            ValueTask.FromResult(HttpResponse.AcceptTunnel(async (channel, token) =>
            {
                saved = channel;
                transport.pause = true;
                read = channel.ReadAsync(new byte[1]).AsTask();
                // Reading and writing may overlap, two reads may not.
                await channel.WriteAsync("hello"u8.ToArray());
                try { await channel.ReadAsync(new byte[1]); throw new Exception("Overlapping reads"); }
                catch (InvalidOperationException) { }
                if (!abandon) await read;
            })));
        await transport.cancelled.Task.WaitAsync(Limit);
        if (run.IsCompleted) throw new Exception("Transport lease ended during pending read");
        transport.release.SetResult();
        try
        {
            await run.WaitAsync(Limit);
            throw new Exception("Suppressed failed read");
        }
        // The lease can end just before the read's own task completes.
        catch (IOException) when (abandon || ((IAsyncResult)read).AsyncWaitHandle.WaitOne(Limit) && read.IsCanceled) { }
        catch (OperationCanceledException) when (!abandon) { }
        try { await read; throw new Exception("Read succeeded after cancellation"); }
        catch (OperationCanceledException) { }
        if (transport.disposed || !transport.output.WrittenSpan.EndsWith("\r\n\r\nhello"u8))
            throw new Exception("Lost caller ownership or protocol output");
        try { await saved.FlushAsync(); throw new Exception("A stale owner could flush"); }
        catch (ObjectDisposedException) { }
    }

    static async Task Validate(byte[] input, ServerOptions options, HttpResponse response, int status, int calls)
    {
        using var stream = new ServerHandoffLifetime(input);
        int count = 0;
        await HttpServer.ServeConnectionAsync(stream, options, (_, _) =>
        {
            count++;
            return ValueTask.FromResult(response);
        });
        string wire = System.Text.Encoding.ASCII.GetString(stream.output.WrittenSpan);
        if (calls != count || !wire.StartsWith($"HTTP/1.1 {status} ") ||
            !wire.EndsWith("Content-Length: 0\r\n\r\n") || !wire.Contains("\r\nConnection: close\r\n"))
            throw new InvalidDataException(wire);
    }

    public static async Task Check()
    {
        static ValueTask Unexpected(ServerHandoff stream, CancellationToken cancellation) =>
            throw new Exception("Unexpected protocol owner");
        var upgrade = HttpResponse.AcceptUpgrade(Unexpected);
        var tunnel = HttpResponse.AcceptTunnel(Unexpected);
        await Validate(Tunnel, new(), tunnel, 501, 0);
        await Validate(Tunnel, Options with { MaxRequests = 1 }, tunnel, 400, 0);
        await Validate(Tunnel, Options, new HttpResponse(200), 500, 1);
        await Validate(Tunnel, Options, upgrade, 500, 1);
        await Validate(Upgrade, Options, tunnel, 500, 1);
        await Validate(Upgrade, new(), upgrade, 500, 1);
        await Validate(Upgrade, Options, upgrade with { StatusCode = 200 }, 500, 1);
        await Validate(Tunnel, Options, tunnel with { Body = new byte[1] }, 500, 1);
        upgrade.Trailers.Add(new("X-Test", "field"));
        await Validate(Upgrade, Options, upgrade, 500, 1);
        foreach (var name in new[] { "Content-Length", "Connection", "Upgrade", "Transfer-Encoding" })
        {
            var invalid = HttpResponse.AcceptTunnel(Unexpected);
            invalid.Headers.Add(new(name, "0"));
            await Validate(Tunnel, Options, invalid, 500, 1);
        }
        foreach (var options in new[] { Options with { TunnelAuthority = "no-port" },
            Options with { UpgradeProtocol = "" }, Options with { UpgradeProtocol = "chat/" },
            Options with { UpgradeProtocol = "chat,other" }, Options with { UpgradeProtocol = "chat\r\n" } })
        {
            try { await Validate(Upgrade, options, upgrade, 500, 1); throw new Exception("Invalid option"); }
            catch (ArgumentException) { }
        }
        await WithPendingRead(true);
        await WithPendingRead(false);
        Console.WriteLine("Server handoff eligibility, envelope, lifetime and cancellation checks passed");
    }
}
