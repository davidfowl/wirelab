using System.Diagnostics;
using System.Net.Sockets;
using Http11;

// #10. Handlers block every thread the pool may have. Does the end of the grace
// period still reach the others in time?
static class BlockedStopProbe
{
    static readonly TimeSpan Grace = TimeSpan.FromMilliseconds(500), Late = TimeSpan.FromSeconds(3);

    // The same clock, but not TimeProvider.System itself. Its timers run on the pool.
    sealed class HostClock : TimeProvider;

    public static void Run(bool upload, bool hostClock)
    {
        ThreadPool.GetMinThreads(out int threads, out int ports);
        ThreadPool.SetMaxThreads(threads, ports);
        using var gate = new ManualResetEventSlim();
        using var cancelled = new ManualResetEventSlim();
        using var waiting = new CountdownEvent(1);
        using var stop = new CancellationTokenSource();
        var clock = new Stopwatch();
        double after = -1;
        var options = new ServerOptions { Port = 0, ShutdownTimeout = Grace, TimeProvider = hostClock ? new HostClock() : TimeProvider.System };
        using var listener = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        listener.Bind(new System.Net.IPEndPoint(System.Net.IPAddress.Loopback, 0));
        listener.Listen(64);

        async ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken token)
        {
            if (request.Method == "GET")
            {
                gate.Wait(CancellationToken.None);
                return new HttpResponse(204);
            }
            waiting.Signal();
            // The registration sees the cancellation itself. What the handler does
            // next needs a free thread, which is up to the application.
            using var seen = token.Register(() => { after = clock.Elapsed.TotalMilliseconds; cancelled.Set(); });
            if (upload) await body.ReadAsync(new byte[10]);
            else await Task.Delay(Timeout.Infinite, token);
            throw new InvalidDataException("the wait ended without a cancellation");
        }

        var served = HttpServer.ListenGracefullyAsync(listener, options, Handle, stop.Token);
        var peers = new List<Socket>();
        void Send(string head)
        {
            var peer = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
            peer.Connect(listener.LocalEndPoint!);
            peer.Send(System.Text.Encoding.ASCII.GetBytes(head));
            peers.Add(peer);
        }
        Send("POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 10\r\n\r\n");
        if (!waiting.Wait(Late)) throw new TimeoutException("the first handler did not start");
        for (int i = 0; i < 4 * threads; i++) Send("GET / HTTP/1.1\r\nHost: x\r\n\r\n");
        var until = Stopwatch.StartNew();
        int free;
        do
        {
            Thread.Sleep(10);
            ThreadPool.GetAvailableThreads(out free, out _);
        } while (free > 0 && until.Elapsed < Late);
        if (free > 0) throw new TimeoutException($"{free} threads of the pool are still free");

        clock.Start();
        stop.Cancel();
        bool told = cancelled.Wait(Late);
        gate.Set();
        var result = served.GetAwaiter().GetResult();
        foreach (var peer in peers) peer.Dispose();
        if (result != ShutdownResult.TimedOut) throw new InvalidDataException($"unexpected {result}");
        Console.WriteLine(told ? $"cancelled {after:F1}" : "late");
    }
}
