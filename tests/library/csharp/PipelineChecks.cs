using Http11;
using System.Net.Sockets;

static class PipelineChecks
{
    sealed class Peer(byte[] data, int width) : TestConnection(data, width)
    {
        public int Written => output.WrittenCount;
    }

    public static async Task Check()
    {
        byte[] image = "HTTP/1.1 103 Early Hints\r\nX-I: x\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 7\r\nX-A: first\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 1\r\nX-A: second\r\n\r\nz"u8.ToArray();
        ClientRequest[] batch = [new("HEAD", "/1"), new("GET", "/2")];
        for (int width = 1; width <= image.Length; width++)
        {
            await using var client = new ClientConnection(new Peer(image, width), "test");
            List<ClientResponse> seen = [];
            await client.PipelineAsync(batch, (response, _) => { seen.Add(response); return default; });
            if (seen.Count != 2 || !seen[0].Body.IsEmpty || seen[0].Headers.Count != 2 ||
                seen[0].Headers[1].Value != "first" || seen[1].Headers[1].Value != "second" ||
                !seen[1].Body.Span.SequenceEqual("z"u8) || !client.CanSend)
                throw new Exception($"Lost response ownership at width {width}");
        }

        var peer = new Peer([..image, 33], image.Length + 1);
        await using var connection = new ClientConnection(peer, "test", new() { MaxPipelineRequests = 2 });
        ClientRequest oversized = new("GET", "/");
        for (int i = 0; i < 8; i++) oversized.Headers.Add(new("X", new string('a', 8186)));
        ClientRequest[][] invalid = [[], [..batch, batch[1]], [batch[0], new("GET", "bad")],
            [batch[0], new("GET", "/", new byte[1])], [batch[0], oversized],
            [batch[0], new("GET", "/") { ExpectContinue = true }]];
        foreach (var bad in invalid)
        {
            try
            {
                await connection.PipelineAsync(bad, (_, _) => throw new Exception());
                throw new Exception("Accepted invalid batch");
            }
            catch (Exception e) when (e is InvalidDataException or ArgumentOutOfRangeException) { }
            if (!connection.CanSend || peer.Written != 0) throw new Exception("Preflight committed a prefix");
        }
        int count = 0;
        await connection.PipelineAsync(batch, (_, _) => { count++; return default; });
        if (count != 2 || connection.CanSend) throw new Exception("Unowned buffered suffix");

        using var stop = new CancellationTokenSource();
        await using var cancelled = new ClientConnection(new Peer(image, image.Length), "test");
        int callbacks = 0;
        try
        {
            await cancelled.PipelineAsync(batch, (_, _) => { callbacks++; stop.Cancel(); return default; }, stop.Token);
            throw new Exception("Ignored cancellation");
        }
        catch (OperationCanceledException) when (callbacks == 1 && !cancelled.CanSend) { }
        Console.WriteLine($"Pipeline passed {image.Length} read widths, {invalid.Length} preflight failures, surplus and cancellation");
    }

    public static async Task Forward(int port, string method, string host, string path, string mode)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        await using var client = new ClientConnection(socket.GetStream(), "proxy.test:8080");
        ClientRequest request = new(method, path) { ForwardAuthority = host };
        if (mode == "header") request.Headers.Add(new("hOsT", "other.test"));
        ClientRequest[] batch = [new("HEAD", "/first") { ForwardAuthority = "first.test" },
            request, new("OPTIONS", "*")];
        int count = 0;
        try
        {
            await client.PipelineAsync(batch, (response, _) =>
            {
                if (response.StatusCode != 204) throw new Exception("Wrong response");
                count++;
                return default;
            });
            if (count != 3) throw new Exception("Incomplete batch");
        }
        catch (InvalidDataException) when (count == 0 && client.CanSend) { }
        var post = new ClientRequest("POST", "/last", "ok"u8.ToArray()) { ForwardAuthority = "last.test" };
        if ((await client.SendAsync(post)).StatusCode != 204 ||
            (await client.SendAsync(new("GET", "/next"))).StatusCode != 204 || client.CanSend)
            throw new Exception("Lost successor");
        Console.WriteLine(count);
    }

    // One reply, then a second use of the connection once the test says so.
    public static async Task Reuse(int port, string kind)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}");
        Console.WriteLine((await client.SendAsync(new("GET", "/1"))).StatusCode);
        Console.ReadLine();
        int status = 0;
        try
        {
            if (kind == "pipeline") await client.PipelineAsync([new("GET", "/2")], (reply, _) => { status = reply.StatusCode; return default; });
            else if (kind == "upgrade") { await using var owner = await client.UpgradeAsync("/2", "chat"); status = owner.StatusCode; }
            else status = (await client.SendAsync(new("GET", "/2"))).StatusCode;
            Console.WriteLine(status);
        }
        catch (IOException) { Console.WriteLine($"refused {(client.CanSend ? 1 : 0)}"); }
    }

    // Fields that would break the head are refused before a byte is sent. A sound one then goes out.
    public static async Task Fields(int port)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}");
        static ClientRequest With(string name, string value) => new("GET", "/1") { Headers = { new(name, value) } };
        foreach (var bad in new[] { With("X-A", "a\r\nb"), With("X-A", "a\rb"), With("X-A", "a\nb"), With("X-A", "a\r\n b"), With("X-A", "a\0b"),
            With("X A", "1"), With("X-A\r\n", "1"), With("", "1"), With("Transfer-Encoding", "1"), With("Content-Length", "1"),
            With("TE", "chunked"), With("Connection", "x"), With("Host", "other.test"), With("Expect", "100-continue"),
            With("Upgrade", "x"), With("Trailer", "x"), With("Keep-Alive", "x"), With("Proxy-Connection", "x"),
            new("HEAD", "/1") { Body = "ok"u8.ToArray() }, new("GET", $"127.0.0.1:{port}") })
        {
            try { await client.SendAsync(bad); }
            catch (Exception e) when (e is System.IO.InvalidDataException or ArgumentException) { if (client.CanSend) continue; }
            throw new Exception("Accepted a bad field");
        }
        Console.WriteLine((await client.SendAsync(With("X-A", "one\ttwo"))).StatusCode);
        Console.WriteLine((await client.SendAsync(new("POST", "/2"))).StatusCode);
    }

    // One exchange, then keep the client alive and never dispose it. Only the library can close.
    public static async Task Hold(int port, string kind, int limitMs)
    {
        var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}", new() { ExchangeTimeout = TimeSpan.FromMilliseconds(limitMs) });
        try
        {
            if (kind == "pipeline") await client.PipelineAsync([new("GET", "/1")], (_, _) => default);
            else await client.SendAsync(new("GET", "/1"));
        }
        catch (Exception e) when (e is System.IO.IOException or System.IO.InvalidDataException or OperationCanceledException or TimeoutException) { }
        Console.WriteLine(client.CanSend ? "ready" : "closed");
        if (kind == "again")
        {
            Console.ReadLine();
            try { Console.WriteLine((await client.SendAsync(new("GET", "/2"))).StatusCode); }
            catch (IOException) { Console.WriteLine("refused"); }
        }
        await Task.Delay(TimeSpan.FromSeconds(30));
        GC.KeepAlive(client);
        GC.KeepAlive(socket);
    }

    // One use of the connection that says close, then an attempt at another send.
    public static async Task Close(int port, string kind)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}");
        var seen = new List<int>();
        ValueTask Seen(ClientResponse reply, CancellationToken _) { seen.Add(reply.StatusCode); return default; }
        try
        {
            if (kind == "pipeline") await client.PipelineAsync([new("GET", "/1"), new("GET", "/2") { Close = true }], Seen);
            else if (kind == "middle") await client.PipelineAsync([new("GET", "/1") { Close = true }, new("GET", "/2")], Seen);
            else if (kind == "upload")
                seen.Add((await client.SendAsync(new("POST", "/1") { Upload = new(new MemoryStream([97])), Close = true })).StatusCode);
            else if (kind == "expect")
                seen.Add((await client.SendAsync(new("POST", "/1", new byte[] { 97 }) { ExpectContinue = true, Close = true })).StatusCode);
            else
                seen.Add((await client.SendAsync(new("GET", "/1") { Close = true, Headers = { new("X-Test", "one") } })).StatusCode);
            Console.WriteLine($"{string.Join(' ', seen)} {(client.CanSend ? 1 : 0)}");
        }
        catch (InvalidDataException) { Console.WriteLine($"invalid {(client.CanSend ? 1 : 0)}"); }
        Console.ReadLine();
        try { Console.WriteLine((await client.SendAsync(new("GET", "/3"))).StatusCode); }
        catch (Exception e) when (e is IOException or InvalidOperationException) { Console.WriteLine("refused"); }
    }

    public static async Task Observe(int port, string mode)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}",
            new() { MaxInterim = 1, MaxPipelineRequests = 3 });
        ClientRequest[] requests = [new("HEAD", "/1"), new("GET", "/2"), new("OPTIONS", "*")];
        try
        {
            await client.PipelineAsync([requests[0], new("POST", "/2")], (_, _) => throw new Exception());
            throw new Exception("Accepted POST");
        }
        catch (InvalidDataException) when (client.CanSend) { }
        bool ok = false;
        try
        {
            await client.PipelineAsync(requests, async (reply, token) =>
            {
                if (client.CanSend) throw new Exception("Premature reuse");
                await Task.Yield();
                requests[1] = new("HEAD", "/changed");
                int sum = 0;
                foreach (byte b in reply.Body.Span) sum += b;
                Console.WriteLine($"{reply.StatusCode} {reply.Body.Length} {sum} {reply.Trailers.Count}");
                if (mode == "stop") throw new IOException("Stop delivery");
            });
            ok = true;
        }
        catch (Exception e) when (e is IOException or InvalidDataException) { }
        Console.WriteLine($"end {(ok ? 1 : 0)} {(client.CanSend ? 1 : 0)}");
        if (client.CanSend)
        {
            var next = await client.SendAsync(new("GET", "/next"));
            if (next.StatusCode != 204 || client.CanSend) throw new Exception("Successor failed");
        }
    }
}
