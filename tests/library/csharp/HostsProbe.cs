using Http11;
using System.Net.Sockets;

/// <summary>One client for many hosts, for tests/library/client_hosts.py. Every host is the same port here.</summary>
static class HostsProbe
{
    public static async Task Run(int port, int most, int each, int waitMs, int idleMs, string? roots = null)
    {
        var hosts = new ClientHosts(new()
        {
            Tls = roots == null ? null : new() { Roots = await File.ReadAllTextAsync(roots) },
            MaxConnections = most,
            Host = new() { MaxConnections = each, WaitTimeout = TimeSpan.FromMilliseconds(waitMs), IdleTimeout = TimeSpan.FromMilliseconds(idleMs) },
            Open = async (host, at, cancellation) =>
            {
                Console.WriteLine($"open {host} {at}");
                if (host == "closed.test") throw new IOException("Nobody is there");
                if (host == "slow.names") await Task.Delay(1500, cancellation);
                var socket = new Socket(SocketType.Stream, ProtocolType.Tcp);
                try { await socket.ConnectAsync("127.0.0.1", port, cancellation); }
                catch (Exception) { socket.Dispose(); throw; }
                return new NetworkStream(socket, ownsSocket: true);
            }
        });
        var running = new List<Task>();
        using var input = new StreamReader(Console.OpenStandardInput());
        while (await input.ReadLineAsync() is { } line)
        {
            switch (line.Split('\t'))
            {
                case ["send", var id, var authority]: running.Add(Send(id, authority)); break;
                case ["pools"]: Console.WriteLine($"pools {hosts.Count}"); break;
                case ["close"]: await hosts.DisposeAsync(); Console.WriteLine("closed"); break;
                default: throw new InvalidDataException(line);
            }
        }
        await Task.WhenAll(running);
        await hosts.DisposeAsync();

        async Task Send(string id, string authority)
        {
            string said;
            try { said = System.Text.Encoding.ASCII.GetString((await hosts.SendAsync(authority, new("GET", "/" + id))).Body.Span); }
            catch (Exception error) when (error is IClientFailure failure)
            {
                said = failure.Reason.ToString().ToLowerInvariant().Replace("pool", "") + (failure.MayHaveBeenSent ? " sent" : "");
            }
            Console.WriteLine($"{id} {said}");
        }
    }
}
