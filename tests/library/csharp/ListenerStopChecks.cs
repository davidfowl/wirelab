using System.Net;
using System.Net.Sockets;
using Http11;

// How a host learns that its listener stopped. ListenAsync ends with a
// cancellation, never as if it had finished by itself. ListenGracefullyAsync
// reports the result. Fault injection showed the first untested (#89).
static class ListenerStopChecks
{
    static ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token) => new(new HttpResponse(204));

    static async Task Served(IPEndPoint address)
    {
        using var client = new TcpClient();
        await client.ConnectAsync(address);
        await client.GetStream().WriteAsync("GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"u8.ToArray());
        using var reader = new StreamReader(client.GetStream());
        string reply = await reader.ReadToEndAsync();
        if (!reply.StartsWith("HTTP/1.1 204 ")) throw new InvalidDataException($"Unexpected reply {reply}");
    }

    public static async Task Check()
    {
        var options = new ServerOptions { MaxConnections = 2 };
        foreach (bool graceful in new[] { false, true })
        {
            using var listener = new TcpListener(IPAddress.Loopback, 0);
            listener.Start();
            using var stop = new CancellationTokenSource();
            Task running = graceful
                ? HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token)
                : HttpServer.ListenAsync(listener.Server, options, Handle, stop.Token);
            await Served((IPEndPoint)listener.LocalEndpoint);
            if (running.IsCompleted) throw new InvalidDataException("The listener ended by itself");
            stop.Cancel();
            Exception error = null;
            try { await running.WaitAsync(TimeSpan.FromSeconds(10)); }
            catch (Exception caught) { error = caught; }
            if (graceful ? error != null || ((Task<ShutdownResult>)running).Result != ShutdownResult.Drained
                         : error is not OperationCanceledException || !running.IsCompleted)
                throw new InvalidDataException($"Stopping {(graceful ? "gracefully" : "at once")} ended with {error?.GetType().Name ?? "no error"}");
        }
        Console.WriteLine("A stopped listener reports a cancellation, and a graceful stop reports that it drained.");
    }
}
