using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using Http11;

// One client, one HTTP/1.1 proxy connection. The separate peer checks every
// request, including warmup, before returning a bodyless 204.
static class ForwardProbe
{
    const string Origin = "origin.test";
    const string Target = "/items?id=7";

    public static async Task Run(string engine, int port, int warmup, int count)
    {
        if (engine == "http11")
        {
            using var socket = new TcpClient { NoDelay = true };
            await socket.ConnectAsync(IPAddress.Loopback, port);
            await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}");
            await Measure(async () =>
            {
                var request = new ClientRequest("GET", Target) { ForwardAuthority = Origin };
                var reply = await client.SendAsync(request);
                if (reply.StatusCode != 204 || !reply.Body.IsEmpty || !client.CanSend)
                    throw new InvalidDataException();
            }, warmup, count);
            return;
        }

        if (engine != "sockets") throw new ArgumentException(nameof(engine));
        var uri = new Uri($"http://{Origin}{Target}");
        using var invoker = new HttpMessageInvoker(new SocketsHttpHandler
        {
            Proxy = new WebProxy($"http://127.0.0.1:{port}"),
            UseCookies = false,
            AllowAutoRedirect = false
        });
        await Measure(async () =>
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, uri);
            using var reply = await invoker.SendAsync(request, CancellationToken.None);
            if (reply.StatusCode != HttpStatusCode.NoContent || reply.Version != HttpVersion.Version11)
                throw new InvalidDataException();
        }, warmup, count);
    }

    static async Task Measure(Func<ValueTask> exchange, int warmup, int count)
    {
        using var process = Process.GetCurrentProcess();
        for (int i = 0; i < warmup; ++i) await exchange();
        var cpu = process.TotalProcessorTime;
        long bytes = GC.GetTotalAllocatedBytes(precise: true);
        long start = Stopwatch.GetTimestamp();
        for (int i = 0; i < count; ++i) await exchange();
        var elapsed = Stopwatch.GetElapsedTime(start);
        bytes = GC.GetTotalAllocatedBytes(precise: true) - bytes;
        cpu = process.TotalProcessorTime - cpu;
        Console.WriteLine($"{bytes},{cpu.Ticks},{elapsed.Ticks},{process.PeakWorkingSet64}");
    }
}
