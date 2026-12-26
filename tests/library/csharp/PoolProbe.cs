using Http11;
using System.Net;
using System.Net.Sockets;

/// <summary>Drives one pool from standard input, for the test shared by the three libraries.</summary>
static class PoolProbe
{
    public static async Task Run(int port, int max, int idleMs, int waitMs)
    {
        await using var pool = new ClientPool($"127.0.0.1:{port}", async cancellation =>
        {
            var socket = new Socket(SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
            try { await socket.ConnectAsync(IPAddress.Loopback, port, cancellation); }
            catch { socket.Dispose(); throw; }
            return new NetworkStream(socket, ownsSocket: true);
        }, new()
        {
            MaxConnections = max,
            IdleTimeout = TimeSpan.FromMilliseconds(idleMs),
            WaitTimeout = TimeSpan.FromMilliseconds(waitMs),
            Connection = new() { ExchangeTimeout = TimeSpan.FromSeconds(2) }
        });
        using var input = new StreamReader(Console.OpenStandardInput());
        var running = new List<Task>();
        // Each call takes its turn at the pool before it first awaits, so the
        // pool sees the lines in order.
        while (await input.ReadLineAsync() is { } line)
            running.Add(line.Split(' ') switch
            {
                ["send", var path] => Send(pool, new("GET", path)),
                ["post", var path] => Send(pool, new("POST", path, "ok"u8.ToArray())),
                ["close"] => Close(pool),
                _ => throw new InvalidDataException(line)
            });
        await Task.WhenAll(running);
    }

    static async Task Send(ClientPool pool, ClientRequest request)
    {
        string outcome;
        try { outcome = (await pool.SendAsync(request)).StatusCode.ToString(); }
        catch (ClientPoolFullException) { outcome = "full"; }
        catch (ObjectDisposedException error) when (error.ObjectName == nameof(ClientPool)) { outcome = "refused"; }
        catch (Exception error)
        {
            Console.Error.WriteLine($"{request.Target} {error.GetType().Name}: {error.Message}");
            outcome = "failed";
        }
        Console.WriteLine($"{request.Target} {outcome}");
    }

    static async Task Close(ClientPool pool)
    {
        await pool.DisposeAsync();
        Console.WriteLine("closed");
    }
}
