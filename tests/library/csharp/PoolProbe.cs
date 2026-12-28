using Http11;
using System.Net;
using System.Net.Sockets;

/// <summary>Drives one pool from standard input, for the test shared by the three libraries.</summary>
static class PoolProbe
{
    public static async Task Run(int port, int max, int idleMs, int waitMs, string[] stream)
    {
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        await using var pool = new ClientPool($"127.0.0.1:{port}", async cancellation =>
        {
            var socket = new Socket(SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
            try { await socket.ConnectAsync(IPAddress.Loopback, port, cancellation); }
            catch { socket.Dispose(); throw; }
            return stream switch
            {
                ["held"] => new HeldStream(socket, release.Task),
                ["wrapped"] => new BufferedStream(new NetworkStream(socket, ownsSocket: true)),
                _ => new NetworkStream(socket, ownsSocket: true)
            };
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
                ["send", var path] => Send(pool, Request(path)),
                ["post", var path] => Send(pool, new("POST", path, "ok"u8.ToArray())),
                ["cancel", var path] => Cancel(pool, Request(path)),
                ["close"] => Close(pool),
                ["release"] => Task.Run(release.SetResult),
                _ => throw new InvalidDataException(line)
            });
        await Task.WhenAll(running);
    }

    // The path names the request, for tests/library/client_interrupt.py.
    static ClientRequest Request(string path) =>
        path.StartsWith("/big") ? new("POST", path, new byte[4 << 20]) :
        path.StartsWith("/expect") ? new("POST", path, "ok"u8.ToArray()) { ExpectContinue = true } :
        new("GET", path);

    static async Task Send(ClientPool pool, ClientRequest request, CancellationToken cancellation = default)
    {
        string outcome;
        try { outcome = (await pool.SendAsync(request, cancellation)).StatusCode.ToString(); }
        catch (ClientPoolFullException) { outcome = "full"; }
        catch (ObjectDisposedException error) when (error.ObjectName == nameof(ClientPool)) { outcome = "refused"; }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { outcome = "cancelled"; }
        catch (Exception error)
        {
            Console.Error.WriteLine($"{request.Target} {error.GetType().Name}: {error.Message}");
            outcome = "failed";
        }
        Console.WriteLine($"{request.Target} {outcome}");
    }

    static async Task Cancel(ClientPool pool, ClientRequest request)
    {
        using var source = new CancellationTokenSource(TimeSpan.FromMilliseconds(500));
        await Send(pool, request, source.Token);
    }

    // Says that it is closing, and stays open until the test lets it.
    sealed class HeldStream(Socket socket, Task release) : NetworkStream(socket, ownsSocket: true)
    {
        public override async ValueTask DisposeAsync()
        {
            if (!release.IsCompleted) Console.WriteLine("closing");
            await release;
            await base.DisposeAsync();
        }
    }

    static async Task Close(ClientPool pool)
    {
        await pool.DisposeAsync();
        Console.WriteLine("closed");
    }
}
