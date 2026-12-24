using System.Diagnostics;
using System.Net.Sockets;
using Http11;

static class PipelinePressure
{
    public static async Task Run(int port, int millis, bool cancel)
    {
        // The test driver supplies a real connected TCP socket on stdin.
        // It sets the queue sizes before connect and samples the send queue.
        using var handle = new SafeSocketHandle(IntPtr.Zero, ownsHandle: true);
        using var socket = new Socket(handle);
        var authority = $"127.0.0.1:{port}";
        if (socket.RemoteEndPoint?.ToString() != authority) throw new IOException("Expected loopback test peer");
        var limit = TimeSpan.FromMilliseconds(millis);
        var options = cancel ? new ClientOptions() : new ClientOptions { ExchangeTimeout = limit };
        await using var client = new ClientConnection(new NetworkStream(socket, ownsSocket: true), authority, options);
        var batch = new List<ClientRequest> { new("HEAD", "/first") };
        string pad = new('x', 7500);
        for (int i = 0; i < 8; i++) batch.Add(new("GET", $"/{i}") { Headers = { new("X-Pad", pad) } });
        using var stop = new CancellationTokenSource();
        int count = 0;
        string status;
        long start = Stopwatch.GetTimestamp();
        if (cancel) stop.CancelAfter(limit);
        try
        {
            await client.PipelineAsync(batch, (response, _) =>
            {
                if (response.StatusCode != 204) throw new IOException("Expected a 204 response");
                count++;
                return default;
            }, stop.Token);
            status = "complete";
        }
        catch (OperationCanceledException) when (!cancel || stop.IsCancellationRequested)
        {
            status = cancel ? "cancelled" : "timeout";
        }
        long elapsed = (long)Stopwatch.GetElapsedTime(start).TotalMicroseconds;
        bool ready = client.CanSend;
        ClientResponse reply;
        if (ready)
        {
            reply = await client.SendAsync(new("GET", "/next"));
        }
        else
        {
            try
            {
                await client.SendAsync(new("GET", "/forbidden"));
                throw new IOException("Reused a retired connection");
            }
            catch (InvalidOperationException) { }
            using var tcp = new TcpClient();
            await tcp.ConnectAsync("127.0.0.1", port);
            await using var fresh = new ClientConnection(tcp.GetStream(), authority);
            reply = await fresh.SendAsync(new("GET", "/fresh"));
        }
        if (reply.StatusCode != 204) throw new IOException("Successor failed");
        Console.WriteLine($"{status} {count} {(ready ? 1 : 0)} {elapsed}");
    }
}
