using System.Buffers.Text;
using System.Net;
using System.Net.Sockets;
using Http11;

// Shared schedules in tests/library/body_budget.py. These endpoints expose
// observations only. The library makes every admission and refund decision.
static class BodyBudgetProbe
{
    static readonly HttpResponse Ok = new(200, "ok"u8.ToArray());

    static HttpResponse Number(long value)
    {
        byte[] buffer = new byte[20];
        if (!Utf8Formatter.TryFormat(value, buffer, out int written))
            throw new InvalidOperationException();
        return new(200, buffer.AsMemory(0, written));
    }

    internal static async Task Run(long capacity, int[] ports)
    {
        if (ports.Length != 7) throw new ArgumentException("Expected seven ports", nameof(ports));
        var budget = new RequestBodyBudget(capacity);
        long held = 0, most = 0;
        var shared = new ServerOptions
        {
            MaxBodyBytes = 3, MaxBufferedBodyBytes = 4, BodyBudget = budget,
            ShutdownTimeout = TimeSpan.FromMilliseconds(150)
        };

        async ValueTask<HttpResponse> Buffered(HttpRequest request, CancellationToken token)
        {
            if (request.Path == "/free") return Number(budget.Available);
            if (request.Path == "/most") return Number(Volatile.Read(ref most));

            // Independently measure decoded bytes held by overlapping handlers.
            int bytes = request.Body.Length;
            long now = Interlocked.Add(ref held, bytes);
            try
            {
                long peak = Volatile.Read(ref most);
                while (now > peak) peak = Interlocked.CompareExchange(ref most, now, peak);
                // Match the one-millisecond hold in the Blood probe.
                await Task.Delay(1, token);
                return Ok;
            }
            finally { Interlocked.Add(ref held, -bytes); }
        }

        async ValueTask<HttpResponse> Streaming(HttpRequest request, HttpRequestBody body, CancellationToken token)
        {
            await body.DrainAsync();
            return Number(budget.Available);
        }

        // As in the Blood probe, each independent host accepts one peer at
        // a time and owns its transport. The load driver uses both hosts.
        async Task Host(int port)
        {
            using var listener = new TcpListener(IPAddress.Loopback, port);
            listener.Start();
            while (true)
            {
                using var client = await listener.AcceptTcpClientAsync();
                try { await HttpServer.ServeConnectionAsync(client.GetStream(), shared, Buffered); }
                catch (IOException) { } // The abort schedule closes mid-upload.
            }
        }

        using var stop = new CancellationTokenSource();
        var first = HttpServer.ListenGracefullyAsync(shared with { Port = ports[0] }, Buffered, stop.Token);
        Task[] remaining =
        [
            HttpServer.ListenAsync(shared with { Port = ports[1] }, Buffered),
            Host(ports[2]), Host(ports[3]),
            HttpServer.ListenAsync(shared with { Port = ports[4], BodyBudget = null }, Buffered),
            HttpServer.ListenAsync(shared with { Port = ports[5], BodyBudget = null }, Buffered),
            HttpServer.ListenAsync(shared with { Port = ports[6] }, Streaming)
        ];
        // Report startup failures immediately so the driver can retry a port.
        var command = Task.Run(Console.ReadLine);
        var finished = await Task.WhenAny([first, command, .. remaining]);
        await finished;
        if (finished != command || await command != "stop")
            throw new InvalidOperationException("Expected stop command");
        stop.Cancel();
        await first;
        Console.WriteLine("stopped");
        // The driver keeps using the other six ports until it ends the process.
        await await Task.WhenAny(remaining);
    }
}
