using System.Net;
using System.Net.Sockets;
using Http11;

// #436. The write deadline passes at one exact byte of a reply. The clock jumps
// once that many bytes are in the client's socket, which loopback fills before
// a send returns. A whole reply must end in order. One byte less is a reset.
static class ReplyEndChecks
{
    sealed class Clock(Func<bool> passed) : TimeProvider
    {
        public override long GetTimestamp() => base.GetTimestamp() + (passed() ? 3600 * TimestampFrequency : 0);
    }

    static async ValueTask Pieces(HttpResponseBody body, CancellationToken token, bool linked)
    {
        using var own = new CancellationTokenSource();
        for (int i = 0; i < 2; i++) await body.WriteAsync(new byte[1000], linked ? own.Token : token);
    }

    public static async Task Check()
    {
        var path = Path.GetTempFileName();
        try
        {
            File.WriteAllBytes(path, new byte[5000]);
            // The last number is the size of the last write, if it arrives by itself.
            (string Name, Func<HttpResponse> Reply, int Last)[] replies =
            [
                ("small", () => new(200, new byte[5]), 0),
                ("large", () => new(200, new byte[200_000]), 0),
                ("empty", () => new(204), 0),
                ("file", () => HttpResponse.File(File.OpenHandle(path), 0, 5000), 0),
                ("fixed stream", () => HttpResponse.Stream((body, token) => Pieces(body, token, false), 2000), 1000),
                ("fixed stream, own token", () => HttpResponse.Stream((body, token) => Pieces(body, token, true), 2000), 1000),
                ("chunked stream", () => HttpResponse.Stream((body, token) => Pieces(body, token, false)), 5),
            ];
            foreach (var (name, reply, last) in replies)
            {
                int size = await Run(name, reply, int.MaxValue, whole: true);
                await Run(name, reply, size, whole: true);
                if (last != 0) await Run(name, reply, size - last, whole: false);
            }
        }
        finally { File.Delete(path); }
        Console.WriteLine("Reply end: a whole reply ends in order at its deadline, and a short one is reset.");
    }

    static async Task<int> Run(string name, Func<HttpResponse> reply, int until, bool whole)
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Server.ReceiveBufferSize = 1 << 20;
        listener.Server.SendBufferSize = 1 << 20;
        listener.Start();
        using var client = new Socket(SocketType.Stream, ProtocolType.Tcp) { ReceiveBufferSize = 1 << 20 };
        client.Connect(listener.LocalEndpoint);
        var metrics = new ServerMetrics();
        int ended = 0;
        // Never look at a socket that is closed, and keep the time once it has passed.
        var clock = new Clock(() => Volatile.Read(ref ended) != 0 || client.Available >= until && Interlocked.Exchange(ref ended, 1) >= 0);
        using var stop = CancellationTokenSource.CreateLinkedTokenSource(limit.Token);
        var host = HttpServer.ListenGracefullyAsync(listener.Server,
            new ServerOptions { TimeProvider = clock, Metrics = metrics, MaxConnections = 1 },
            (HttpRequest _, CancellationToken _) => ValueTask.FromResult(reply()), stop.Token);
        client.Send("GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8);
        var outcome = until == int.MaxValue ? ExchangeOutcome.Completed : ExchangeOutcome.ResponseTimeout;
        while (metrics[outcome] == 0) await Task.Delay(1, limit.Token);
        var data = new byte[64 << 10];
        int size = 0;
        bool reset = false;
        try
        {
            while (await client.ReceiveAsync(data, limit.Token) is > 0 and var count) size += count;
        }
        catch (SocketException error) when (error.SocketErrorCode == SocketError.ConnectionReset) { reset = true; }
        if (reset == whole || whole && until != int.MaxValue && size != until)
            throw new InvalidDataException($"{name}, deadline after {until} bytes: {size} bytes, {(reset ? "then a reset" : "then an ordinary end")}");
        stop.Cancel();
        await host.WaitAsync(limit.Token);
        return size;
    }
}
