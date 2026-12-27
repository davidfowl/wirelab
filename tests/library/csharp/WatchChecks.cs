using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

// The thread that waits for sockets also serves them (#295). Over real
// sockets, check that no report is lost, that a blocked handler holds up
// nobody, and that nothing passes from one connection to the next.
static class WatchChecks
{
    static readonly TimeSpan Soon = TimeSpan.FromSeconds(3);
    static readonly AsyncLocal<string?> Mark = new();
    static readonly SemaphoreSlim Release = new(0);
    static int blocked, together;

    public static async Task Check(bool portable)
    {
        if (portable) AppContext.SetSwitch("Http11.PortableSockets", true);
        // Otherwise the pool would need seconds to run this many blocked handlers.
        ThreadPool.SetMinThreads(64, 64);
        using var reserve = new TcpListener(IPAddress.Loopback, 0);
        reserve.Start();
        int port = ((IPEndPoint)reserve.LocalEndpoint).Port;
        reserve.Stop();
        using var stop = new CancellationTokenSource();
        Task<ShutdownResult> serving;
        // Without a flowing context, only the listener keeps requests apart.
        using (ExecutionContext.SuppressFlow())
            serving = HttpServer.ListenGracefullyAsync(new ServerOptions { Port = port, MaxConnections = 512 }, Handle, stop.Token);
        await Step("one thread waits and serves", SameThread(port, portable));
        await Step("a report before the reader waits", Reports(port));
        await Step("input beyond one read", Large(port));
        await Step("a client that ends its side at once", Ended(port));
        await Step("a reply larger than the socket takes", SlowReader(port));
        await Step("many blocked handlers", Blocked(port, portable));
        await Step("requests found together", Together(port));
        await Step("handler context", Context(port));
        // A stop has to reach reads that wait on the watch.
        var idle = new List<TcpClient>();
        for (int i = 0; i < 20; i++) idle.Add(await Warm(port));
        await stop.CancelAsync();
        await Step("stop", serving);
        foreach (var client in idle) client.Dispose();
        if (await serving != ShutdownResult.Drained) throw new InvalidDataException("stop: not drained");
        Console.WriteLine($"Socket watch checks passed{(portable ? " with portable sockets" : "")}");
    }

    static async Task Step(string name, Task work)
    {
        try { await work.WaitAsync(TimeSpan.FromSeconds(30)); }
        catch (Exception ex) { throw new InvalidDataException($"{name}: {ex.GetType().Name} {ex.Message}", ex); }
    }

    static ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
    {
        switch (request.Path)
        {
            case "/thread": return new(HttpResponse.Text(Thread.CurrentThread.Name ?? ""));
            case "/echo": return new(new HttpResponse(200, request.Body.ToArray()));
            case "/large": return new(new HttpResponse(200, new byte[8 << 20]));
            case "/block":
                Interlocked.Increment(ref blocked);
                Release.Wait(token);
                return new(HttpResponse.Text("freed"));
            // The first of four waits, without its thread, for the other three.
            case "/together":
                if (Interlocked.Increment(ref together) % 4 == 1)
                {
                    int target = Volatile.Read(ref together) / 4 * 4 + 4;
                    long start = Stopwatch.GetTimestamp();
                    while (Volatile.Read(ref together) < target)
                    {
                        if (Stopwatch.GetElapsedTime(start) > Soon) throw new TimeoutException();
                        Thread.Sleep(1);
                    }
                }
                return new(HttpResponse.Text("met"));
            // Finish on a pool thread, while the watch goes on.
            case "/pool": return Elsewhere();
            case "/mark":
                string before = SynchronizationContext.Current == null ? Mark.Value ?? "clean" : "a context";
                SynchronizationContext.SetSynchronizationContext(new());
                Mark.Value = "left behind";
                return new(HttpResponse.Text(before));
            default: return new(HttpResponse.Text("ok"));
        }
    }

    static async ValueTask<HttpResponse> Elsewhere()
    {
        await Task.Yield();
        return HttpResponse.Text("ok");
    }

    static byte[] Get(string path) => Encoding.ASCII.GetBytes($"GET {path} HTTP/1.1\r\nHost: a\r\n\r\n");

    static async Task<TcpClient> Connect(int port)
    {
        var client = new TcpClient { NoDelay = true };
        await client.ConnectAsync(IPAddress.Loopback, port);
        return client;
    }

    static async Task<TcpClient> Warm(int port)
    {
        var client = await Connect(port);
        await Expect(client, Get("/"), "ok");
        // Let the server wait for the next request.
        await Task.Delay(2);
        return client;
    }

    static Task<string> Reply(TcpClient client) => Reply(client.GetStream());

    static async Task<string> Reply(NetworkStream stream)
    {
        using var late = new CancellationTokenSource(Soon);
        var head = new StringBuilder();
        var one = new byte[1];
        while (!head.ToString().EndsWith("\r\n\r\n"))
        {
            if (await stream.ReadAsync(one, late.Token) == 0) throw new EndOfStreamException();
            head.Append((char)one[0]);
        }
        string text = head.ToString();
        if (!text.StartsWith("HTTP/1.1 200 ")) throw new InvalidDataException(text);
        int at = text.IndexOf("Content-Length: ") + 16;
        var body = new byte[int.Parse(text.AsSpan(at, text.IndexOf('\r', at) - at))];
        await stream.ReadExactlyAsync(body, late.Token);
        return Encoding.ASCII.GetString(body);
    }

    static async Task Expect(TcpClient client, byte[] request, string body)
    {
        await client.GetStream().WriteAsync(request);
        string actual = await Reply(client);
        if (actual != body) throw new InvalidDataException($"got {actual.Length} bytes: {actual[..Math.Min(actual.Length, 40)]}");
    }

    static async Task SameThread(int port, bool portable)
    {
        using var client = await Warm(port);
        int own = 0;
        for (int i = 0; i < 90; i++)
        {
            await client.GetStream().WriteAsync(Get("/thread"));
            if (await Reply(client) == "HTTP watch") own++;
            // The first requests are compiled as they run, which can take long
            // enough for the other thread to step in.
            await Task.Delay(1);
        }
        if (portable ? own != 0 : own < 45) throw new InvalidDataException($"{own} of 90");
    }

    // Input that arrives while the request is still served is reported before
    // the connection waits for it.
    static async Task Reports(int port)
    {
        async Task Client(int seed)
        {
            var random = new Random(seed);
            byte[] request = Get(seed % 4 == 0 ? "/" : "/pool");
            for (int round = 0; round < 12; round++)
            {
                using var client = await Connect(port);
                client.Client.NoDelay = true;
                for (int i = 0; i < 90; i++)
                {
                    int cut = random.Next(1, request.Length);
                    client.Client.Send(request, 0, cut, SocketFlags.None);
                    if (random.Next(4) == 0) await Task.Yield();
                    client.Client.Send(request, cut, request.Length - cut, SocketFlags.None);
                    if (await Reply(client) != "ok") throw new InvalidDataException();
                }
            }
        }
        await Task.WhenAll(Enumerable.Range(0, 16).Select(seed => Task.Run(() => Client(seed))));
    }

    static async Task Large(int port)
    {
        using var client = await Connect(port);
        foreach (int size in new[] { 8192, 16384 - 70, 100_000, 1 << 20 })
        {
            string body = new('x', size);
            byte[] request = Encoding.ASCII.GetBytes($"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: {size}\r\n\r\n{body}");
            var reply = Reply(client);
            await client.GetStream().WriteAsync(request);
            if (await reply != body) throw new InvalidDataException($"{size}");
        }
    }

    static async Task Ended(int port)
    {
        for (int i = 0; i < 100; i++)
        {
            using var client = i % 2 == 0 ? await Connect(port) : await Warm(port);
            var stream = client.GetStream();
            client.Client.Send(Get("/"));
            client.Client.Shutdown(SocketShutdown.Send);
            if (await Reply(stream) != "ok") throw new InvalidDataException();
            using var late = new CancellationTokenSource(Soon);
            if (await stream.ReadAsync(new byte[1], late.Token) != 0) throw new InvalidDataException("more input");
        }
    }

    static async Task SlowReader(int port)
    {
        using var client = await Warm(port);
        await client.GetStream().WriteAsync(Get("/large"));
        await Task.Delay(300);
        if ((await Reply(client)).Length != 8 << 20) throw new InvalidDataException();
        await Expect(client, Get("/"), "ok");
    }

    static async Task Together(int port)
    {
        var clients = new List<TcpClient>();
        for (int i = 0; i < 4; i++) clients.Add(await Warm(port));
        byte[] request = Get("/together");
        for (int round = 0; round < 60; round++)
        {
            foreach (var client in clients) client.Client.Send(request);
            foreach (var client in clients)
                if (await Reply(client) != "met") throw new InvalidDataException();
        }
        foreach (var client in clients) client.Dispose();
    }

    static int WatchThreads()
    {
        int count = 0;
        foreach (string thread in Directory.GetDirectories("/proc/self/task"))
        {
            // A retired worker can disappear between enumeration and read.
            // A failed read of a live worker must not lower the count.
            try { if (File.ReadAllText($"{thread}/comm").TrimEnd('\n') == "HTTP watch") count++; }
            catch (IOException) when (!Directory.Exists(thread)) { }
        }
        return count;
    }

    static async Task Blocked(int port, bool portable)
    {
        // A watcher, its understudy, and one lost thread for each processor.
        int count = 3 * Environment.ProcessorCount, most = Environment.ProcessorCount + 2;
        var held = new List<TcpClient>();
        using var quick = await Warm(port);
        for (int i = 0; i < count; i++) held.Add(await Warm(port));
        for (int i = 0; i < count; i++)
        {
            held[i].Client.Send(Get("/block"));
            while (Volatile.Read(ref blocked) <= i) await Task.Delay(1);
            await Expect(quick, Get("/"), "ok");
            // By now requests are served on the watch again. Blocking more
            // often would keep them on the pool for longer each time.
            await Task.Delay(100);
        }
        int threads = OperatingSystem.IsLinux() ? WatchThreads() : 0;
        // #295. Missing thread names cannot count as catching a removed cap.
        if (threads > (portable ? 0 : most))
            throw new InvalidDataException($"too many watcher threads ({threads})");
        if (!portable && OperatingSystem.IsLinux() && threads < 3)
            throw new InvalidDataException($"too few visible watcher threads ({threads})");
        Console.WriteLine($"Blocked {count} handlers with {threads} visible watcher threads");
        Release.Release(count);
        foreach (var client in held)
        {
            if (await Reply(client) != "freed") throw new InvalidDataException();
            await Expect(client, Get("/"), "ok");
            client.Dispose();
        }
    }

    static async Task Context(int port)
    {
        var clients = new List<TcpClient>();
        // Past the pause that follows a blocked handler.
        await Task.Delay(1200);
        for (int i = 0; i < 20; i++) clients.Add(await Warm(port));
        foreach (var client in clients)
        {
            await Expect(client, Get("/mark"), "clean");
            client.Dispose();
        }
    }
}
