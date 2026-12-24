using System.Buffers;
using System.Net.Sockets;
using Http11;

sealed class HandoffProbe(byte[] bytes, int width) : TestConnection(bytes, width)
{
    int fetched, disposals;
    TaskCompletionSource<bool> paused;
    readonly TaskCompletionSource<bool> reading = new(TaskCreationOptions.RunContinuationsAsynchronously);

    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        if (paused != null)
        {
            reading.TrySetResult(true);
            await paused.Task.WaitAsync(token);
        }
        int size = await base.ReadAsync(buffer, token);
        fetched += size;
        return size;
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) disposals++;
        base.Dispose(disposing);
    }

    static async Task Expect<T, TResult>(ValueTask<TResult> task) where T : Exception
    {
        try { await task; }
        catch (T) { return; }
        throw new Exception($"Expected {typeof(T).Name}");
    }

    static ValueTask<ClientHandoff> Start(ClientConnection client, string operation) => operation switch
    {
        "connect" => client.OpenTunnelAsync(),
        "upgrade" => client.UpgradeAsync("/chat", "chat/Ab"),
        "bare" => client.UpgradeAsync("/chat", "chat"),
        _ => throw new ArgumentException(operation)
    };

    public static async Task Run()
    {
        while (await Console.In.ReadLineAsync() is string line)
        {
            string[] args = line.Split(' ');
            var probe = new HandoffProbe(args[2] == "-" ? [] : Convert.FromHexString(args[2]), int.Parse(args[1]));
            await probe.Observe(args[0]);
        }
    }

    static async Task<(int Count, bool Complete)> Batch(ClientConnection client)
    {
        int count = 0;
        try
        {
            await client.PipelineAsync([new("HEAD", "/1"), new("GET", "/2")], async (_, _) =>
            {
                // A callback still owns the connection, including the last
                // callback. A switch can start only once the batch returns.
                await Expect<InvalidOperationException, ClientHandoff>(client.OpenTunnelAsync());
                await Expect<InvalidOperationException, ClientHandoff>(client.UpgradeAsync("/chat", "chat/Ab"));
                count++;
            });
            return (count, true);
        }
        catch (Exception e) when (e is InvalidDataException or EndOfStreamException) { return (count, false); }
    }

    async Task Observe(string operation)
    {
        bool compat = operation.StartsWith("compat-", StringComparison.Ordinal);
        if (compat) operation = operation[7..];
        await using var client = new ClientConnection(this, "origin.test:443",
            new() { MaxInterim = 1, AllowConnectClose = compat });
        if (operation.StartsWith("batch-", StringComparison.Ordinal))
        {
            var (count, complete) = await Batch(client);
            Console.Write($"{count} {(complete ? 1 : 0)} {(client.CanSend ? 1 : 0)} ");
            operation = operation[6..];
        }
        bool retired = !client.CanSend;
        ClientHandoff reply = null;
        try { reply = await Start(client, operation); }
        catch (InvalidOperationException) when (retired) { }
        catch (Exception ex) when (ex is InvalidDataException or EndOfStreamException) { }
        int boundary = fetched;
        if (client.CanSend) throw new Exception("HTTP resumed");
        await Expect<InvalidOperationException, ClientResponse>(client.SendAsync(new("GET", "/again")));
        await Expect<InvalidOperationException, ClientHandoff>(client.OpenTunnelAsync());
        await client.DisposeAsync();
        string status = retired ? "blocked" : "failed", payload = "-";
        if (reply != null)
        {
            if (disposals != 0) throw new Exception("HTTP disposed the new owner's stream");
            await using (reply)
            {
                status = reply.StatusCode.ToString();
                if (reply.Headers.Any(h => h.Name == "x-interim")) throw new Exception("Interim field leaked");
                await reply.Stream.WriteAsync(new byte[] { 0, 255 });
                var received = new ArrayBufferWriter<byte>();
                while (true)
                {
                    int count = await reply.Stream.ReadAsync(received.GetMemory(3)[..3]);
                    if (count == 0) break;
                    received.Advance(count);
                }
                if (received.WrittenCount > 0) payload = Convert.ToHexStringLower(received.WrittenSpan);
            }
        }
        if (disposals != 1) throw new Exception("Expected exactly one transport disposal");
        Console.WriteLine($"{status} {boundary} {payload} {Convert.ToHexStringLower(output.WrittenSpan)}");
    }

    public static async Task Check()
    {
        var input = "HTTP/1.1 200 OK\r\nX-Tunnel: yes\r\n\r\nabc"u8.ToArray();
        var probe = new HandoffProbe(input, input.Length);
        using var cancel = new CancellationTokenSource();
        cancel.Cancel();
        await using (var client = new ClientConnection(probe, "[::1]:443"))
        {
            foreach (string bad in new[] { "", "chat/", "/1", "two,chat", "a/b/c", "chat\r\n", " chat" })
                await Expect<InvalidDataException, ClientHandoff>(client.UpgradeAsync("/", bad));
            await Expect<InvalidDataException, ClientHandoff>(client.UpgradeAsync("bad path", "chat"));
            await Expect<OperationCanceledException, ClientHandoff>(client.OpenTunnelAsync(cancel.Token));
            if (!client.CanSend || probe.output.WrittenCount != 0) throw new Exception("Wrote during validation");
            await using var owner = await client.OpenTunnelAsync();
            if (owner.Headers.Single() != new HttpField("x-tunnel", "yes")) throw new Exception("Lost response field");
            var data = new byte[3];
            await Expect<OperationCanceledException, int>(owner.Stream.ReadAsync(data, cancel.Token));
            if (await owner.Stream.ReadAsync(Memory<byte>.Empty) != 0 || owner.Stream.ReadByte() != 'a' ||
                await owner.Stream.ReadAsync(data, 1, 2) != 2 || !data.AsSpan(1).SequenceEqual("bc"u8))
                throw new Exception("Lost prefix after empty or cancelled read");
        }

        probe = new(input, 1);
        await using (var client = new ClientConnection(probe, "origin.test"))
        {
            await Expect<InvalidDataException, ClientHandoff>(client.OpenTunnelAsync());
            if (!client.CanSend || probe.output.WrittenCount != 0) throw new Exception("Missing port accepted");
        }

        foreach (bool dispose in new[] { true, false })
        {
            probe = new(input, input.Length) { paused = new(TaskCreationOptions.RunContinuationsAsynchronously) };
            using var stop = new CancellationTokenSource();
            await using var client = new ClientConnection(probe, "origin.test:443");
            var pending = client.OpenTunnelAsync(stop.Token);
            await probe.reading.Task.WaitAsync(TimeSpan.FromSeconds(5));
            await Expect<InvalidOperationException, ClientResponse>(client.SendAsync(new("GET", "/")));
            if (dispose)
            {
                // An uncooperative read can still complete after disposal.
                await client.DisposeAsync();
                probe.paused.SetResult(true);
                await Expect<ObjectDisposedException, ClientHandoff>(pending);
            }
            else
            {
                stop.Cancel();
                await Expect<OperationCanceledException, ClientHandoff>(pending);
            }
            if (client.CanSend || probe.disposals != 1) throw new Exception("Incorrect owner after failed handoff");
        }
    }

    public static async Task Tunnel(int port, string destination, bool allowClose)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        var options = new ClientOptions { AllowConnectClose = allowClose };
        await using var client = new ClientConnection(socket.GetStream(), $"localhost:{port}", options);
        if (await Batch(client) != (2, true)) throw new Exception("Pipeline incomplete");
        ClientHandoff owner;
        try { owner = await client.OpenTunnelToAsync(destination); }
        catch (InvalidDataException)
        {
            if (!client.CanSend) { Console.WriteLine("refused"); return; }
            if (await Batch(client) != (2, true)) throw new Exception("Default authority lost");
            Console.WriteLine("invalid");
            return;
        }
        await using (owner)
        {
            if (client.CanSend) throw new Exception("HTTP resumed");
            await client.DisposeAsync();
            Console.WriteLine($"switched {owner.StatusCode}");
            await Console.OpenStandardInput().CopyToAsync(owner.Stream);
            await owner.Stream.CopyToAsync(Console.OpenStandardOutput());
        }
    }

    static async Task CopyEcho(Stream source, Stream destination, int remaining)
    {
        var buffer = ArrayPool<byte>.Shared.Rent(8192);
        try
        {
            while (remaining > 0)
            {
                int n = await source.ReadAsync(buffer.AsMemory(0, Math.Min(buffer.Length, remaining)));
                if (n == 0) throw new EndOfStreamException("Incomplete echo");
                await destination.WriteAsync(buffer.AsMemory(0, n));
                remaining -= n;
            }
        }
        finally { ArrayPool<byte>.Shared.Return(buffer, clearArray: true); }
    }

    public static async Task Echo(string kind, int port, int? expected = null)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        await using var client = new ClientConnection(socket.GetStream(), $"localhost:{port}");
        if (kind.StartsWith("batch-", StringComparison.Ordinal))
        {
            if (await Batch(client) != (2, true) || !client.CanSend) throw new Exception("Pipeline incomplete");
            kind = kind[6..];
        }
        await using var owner = kind == "connect" ? await client.OpenTunnelAsync()
            : await client.UpgradeAsync("/handoff", "fixture/1");
        await client.DisposeAsync();
        // The echo protocol knows how many bytes to expect. A proxy may
        // terminate both directions on FIN (spec/UPGRADE-RELAY.md).
        if (expected is int count)
        {
            ArgumentOutOfRangeException.ThrowIfNegative(count);
            await Task.WhenAll(Console.OpenStandardInput().CopyToAsync(owner.Stream),
                CopyEcho(owner.Stream, Console.OpenStandardOutput(), count));
            socket.Client.Shutdown(SocketShutdown.Send);
            if (await owner.Stream.ReadAsync(new byte[1]) != 0)
                throw new InvalidDataException("Echo exceeded declared length");
            return;
        }

        // Exercise protocols that need EOF before sending their final bytes.
        async Task Send()
        {
            await Console.OpenStandardInput().CopyToAsync(owner.Stream);
            socket.Client.Shutdown(SocketShutdown.Send);
        }
        await Task.WhenAll(Send(), owner.Stream.CopyToAsync(Console.OpenStandardOutput()));
    }
}
