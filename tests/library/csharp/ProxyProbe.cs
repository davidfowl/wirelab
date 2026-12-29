using System.Net;
using System.Net.Sockets;
using Http11;

/// <summary>A server that forwards every request to one origin, for tests/library/proxy.py.</summary>
static class ProxyProbe
{
    public static async Task Run(int origin, int max, int exchangeMs, int waitMs)
    {
        await using var pool = new ClientPool($"127.0.0.1:{origin}", ClientConnect.To("127.0.0.1", origin,
            new() { Allow = static _ => true }), new()
        {
            MaxConnections = max,
            WaitTimeout = TimeSpan.FromMilliseconds(waitMs),
            // tests/library/proxy.py sends a reply of more than 2 GiB.
            Connection = new() { ExchangeTimeout = TimeSpan.FromMilliseconds(exchangeMs), MaxResponseBodyBytes = 3L << 30 }
        });
        var proxy = new Proxy(pool, new() { Name = "wirelab-test", Own = ["X-User"] });
        using var stop = new CancellationTokenSource();
        using var listener = new Socket(SocketType.Stream, ProtocolType.Tcp);
        listener.Bind(new IPEndPoint(IPAddress.Loopback, 0));
        listener.Listen();
        Console.WriteLine(((IPEndPoint)listener.LocalEndPoint!).Port);
        var serving = HttpServer.ListenAsync(listener, new() { ContinueOnRead = true }, (request, body, token) =>
        {
            List<HttpField> fields = [new("X-Forwarded-For", "192.0.2.7")];
            if (request.Path == "/user") fields.Add(new("X-User", "ada"));
            return proxy.ForwardAsync(request, body, fields, token);
        }, stop.Token);
        // Standard input stays open for as long as the test needs the proxy.
        while (Console.Read() >= 0) { }
        stop.Cancel();
        try { await serving; } catch (OperationCanceledException) { }
    }
}
