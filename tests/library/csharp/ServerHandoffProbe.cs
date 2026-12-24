using System.Buffers;
using Http11;

// The adapter supplies transport behavior only. Http11 parses the request,
// writes the switching head and chooses which buffered bytes reach the owner.
sealed class ServerHandoffProbe(byte[] bytes, int width, string mode) : TestConnection(bytes, width)
{
    static readonly ServerOptions Options = new() { TunnelAuthority = "origin.test:443", UpgradeProtocol = "chat/Ab" };
    readonly ArrayBufferWriter<byte> payload = new();
    int fetched, calls, owners, flushed, committed, transfer = -1;
    ServerHandoff saved;

    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        var count = await base.ReadAsync(buffer, token);
        fetched += count;
        return count;
    }

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        if (mode == "write-error")
        {
            await base.WriteAsync(buffer[..Math.Min(7, buffer.Length)], token);
            throw new IOException("Partial head");
        }
        await base.WriteAsync(buffer, token);
    }

    public override async Task FlushAsync(CancellationToken token)
    {
        await Task.Yield();
        token.ThrowIfCancellationRequested();
        if (mode == "flush-error") throw new IOException("Failed flush");
        flushed = output.WrittenCount;
    }

    ValueTask<HttpResponse> Respond(HttpRequest request, CancellationToken token)
    {
        calls++;
        bool tunnel = request.Method == "CONNECT";
        if (mode == "decline" || (!tunnel && request.UpgradeProtocol == null))
            return ValueTask.FromResult(new HttpResponse(403));
        var response = tunnel ? HttpResponse.AcceptTunnel(Own) : HttpResponse.AcceptUpgrade(Own);
        response.Headers.Add(new("X-Accept", "yes"));
        return ValueTask.FromResult(response);
    }

    async ValueTask Own(ServerHandoff channel, CancellationToken token)
    {
        owners++;
        saved = channel;
        transfer = fetched;
        committed = flushed;
        if (mode == "owner-error") throw new InvalidOperationException("Protocol failure");
        if (await channel.ReadAsync(Memory<byte>.Empty) != 0 || fetched != transfer)
            throw new InvalidOperationException("Empty read advanced the channel");
        await channel.WriteAsync(new byte[] { 0, 255 });
        await channel.FlushAsync();
        while (true)
        {
            int n = await channel.ReadAsync(payload.GetMemory(3)[..3]);
            if (n == 0) break;
            payload.Advance(n);
        }
    }

    static string Hex(ReadOnlySpan<byte> value) => value.IsEmpty ? "-" : Convert.ToHexStringLower(value);

    async Task<string> Exchange()
    {
        bool fault = mode is "write-error" or "flush-error" or "owner-error";
        try
        {
            await HttpServer.ServeConnectionAsync(this, Options, Respond);
            if (fault) throw new InvalidOperationException("Expected a failed operation");
        }
        catch (IOException) when (fault) { }
        if (saved != null)
        {
            try { await saved.WriteAsync(new byte[] { 1 }); throw new InvalidOperationException("Stale owner"); }
            catch (ObjectDisposedException) { }
        }
        return $"{calls} {owners} {transfer} {committed} {Hex(payload.WrittenSpan)} {Hex(output.WrittenSpan)}";
    }

    internal static async Task Run()
    {
        while (await Console.In.ReadLineAsync() is string line)
        {
            var fields = line.Split(' ');
            using var probe = new ServerHandoffProbe(fields[2] == "-" ? [] : Convert.FromHexString(fields[2]),
                int.Parse(fields[1]), fields[0]);
            Console.WriteLine(await probe.Exchange());
        }
    }

    internal static Task Listen(int port) => HttpServer.ListenAsync(
        new ServerOptions { Port = port, TunnelAuthority = $"localhost:{port}", UpgradeProtocol = "fixture/1" },
        (request, _) => ValueTask.FromResult(request.Method == "CONNECT" ? HttpResponse.AcceptTunnel(Echo)
            : request is { Path: "/handoff", UpgradeProtocol: not null } ? HttpResponse.AcceptUpgrade(Echo)
            : new HttpResponse(404)));

    static async ValueTask Echo(ServerHandoff channel, CancellationToken token)
    {
        var bytes = ArrayPool<byte>.Shared.Rent(8192);
        try
        {
            while (await channel.ReadAsync(bytes) is int n && n > 0)
                await channel.WriteAsync(bytes.AsMemory(0, n));
        }
        finally { ArrayPool<byte>.Shared.Return(bytes, clearArray: true); }
    }
}
