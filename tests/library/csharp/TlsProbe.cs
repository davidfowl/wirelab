using Http11;
using System.Net;

/// <summary>The public client for conformance/tls/run.py.</summary>
static class TlsProbe
{
    /// <summary>Two connections with one client, one with an equal client and one that trusts more.</summary>
    public static async Task Apart(int port, string roots, string other)
    {
        string mine = File.ReadAllText(roots);
        var one = new ClientTls("origin.test", new() { Roots = mine });
        foreach (var tls in new[] { one, one, new("origin.test", new() { Roots = mine }), new("origin.test", new() { Roots = mine + File.ReadAllText(other) }) })
        {
            var stream = await ClientConnect.To("127.0.0.1", port)(default);
            await using var client = new ClientConnection(await tls.OverAsync(stream), "origin.test");
            await client.SendAsync(new("GET", "/"));
        }
    }

    public static async Task Run(int port, string host, string roots, double seconds)
    {
        var here = new ClientConnectOptions { Resolve = (_, _) => Task.FromResult<IPAddress[]>([IPAddress.Loopback]) };
        await using var pool = new ClientPool($"{host}:{port}", ClientTls.To(host, port, new() { Roots = File.ReadAllText(roots) }, here),
            new() { ConnectTimeout = TimeSpan.FromSeconds(seconds), Connection = new() { ExchangeTimeout = TimeSpan.FromSeconds(5) } });
        try
        {
            var reply = await pool.SendAsync(new("GET", "/") { Close = true });
            Console.WriteLine($"whole {reply.Body.Length}");
        }
        catch (ClientException error)
        {
            Console.Error.WriteLine((error.InnerException ?? error).Message.ReplaceLineEndings(" "));
            Console.WriteLine(error.MayHaveBeenSent ? "cut" : "refused");
        }
    }
}
