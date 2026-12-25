using Http11;
using System.Net;
using System.Net.Sockets;

static class ListenerChecks
{
    static readonly TimeSpan Timeout = TimeSpan.FromSeconds(5);

    internal static async Task Run()
    {
        using var listener = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        listener.Bind(new IPEndPoint(IPAddress.Loopback, 0));
        var options = new ServerOptions { MaxConnections = 2, Port = 0, Backlog = 0 };
        RequestHandler buffered = (request, _) => ValueTask.FromResult(new HttpResponse(204));
        StreamingRequestHandler streaming = async (_, body, _) =>
        {
            await body.DrainAsync();
            return new HttpResponse(204);
        };
        using var cancelled = new CancellationTokenSource();
        cancelled.Cancel();
        try
        {
            await HttpServer.ListenGracefullyAsync(listener, options, buffered, cancelled.Token);
            throw new InvalidOperationException("Accepted a bound socket before Listen");
        }
        catch (ArgumentException error) when (error.ParamName == "listener") { }

        listener.Listen();
        try
        {
            await HttpServer.ListenAsync(listener, options with { MaxConnections = 0 }, streaming, cancelled.Token);
            throw new InvalidOperationException("Skipped service limits on a borrowed listener");
        }
        catch (ArgumentOutOfRangeException error) when (error.ParamName == "MaxConnections") { }

        // A pre-cancelled graceful start validates options before allocating
        // slots. This checks the public range, not the host's socket capacity.
        if (new ServerOptions() is not { MaxConnections: 128, Workers: 128 })
            throw new InvalidOperationException("Unexpected connection default");
        foreach (int count in new[] { 0, 1, 1_025, 16_384, 16_385 })
        foreach (bool alias in new[] { false, true })
        {
            var settings = alias ? options with { Workers = count } : options with { MaxConnections = count };
            if (settings.MaxConnections != count || settings.Workers != count)
                throw new InvalidOperationException($"Connection options disagree for {count}");
            bool invalid = count is 0 or 16_385;
            try
            {
                var result = alias
                    ? await HttpServer.ListenGracefullyAsync(listener, settings, streaming, cancelled.Token)
                    : await HttpServer.ListenGracefullyAsync(listener, settings, buffered, cancelled.Token);
                if (invalid || result != ShutdownResult.Drained)
                    throw new InvalidOperationException($"Unexpected graceful start for {count} slots");
            }
            catch (ArgumentOutOfRangeException error) when (invalid && error.ParamName == "MaxConnections") { }
        }

        foreach (bool nonblocking in new[] { false, true })
        {
            listener.Blocking = !nonblocking;
            foreach (bool graceful in new[] { false, true })
            foreach (bool pull in new[] { false, true })
            {
                // A completed stop must not leave an accept waiting to steal
                // the next connection. Queue it before starting the next run.
                using var peer = new TcpClient();
                await peer.ConnectAsync((IPEndPoint)listener.LocalEndPoint!).WaitAsync(Timeout);
                using var stop = new CancellationTokenSource();
                Task host = (graceful, pull) switch
                {
                    (true, true) => HttpServer.ListenGracefullyAsync(listener, options, streaming, stop.Token),
                    (true, false) => HttpServer.ListenGracefullyAsync(listener, options, buffered, stop.Token),
                    (false, true) => HttpServer.ListenAsync(listener, options, streaming, stop.Token),
                    _ => HttpServer.ListenAsync(listener, options, buffered, stop.Token)
                };
                using var stream = peer.GetStream();
                stream.Write("POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\nConnection: close\r\n\r\nabc"u8);
                using var reader = new StreamReader(stream);
                string reply = await reader.ReadToEndAsync().WaitAsync(Timeout);
                if (!reply.StartsWith("HTTP/1.1 204 ") || !reply.EndsWith("\r\n\r\n"))
                    throw new InvalidDataException(reply);
                peer.Close();
                stop.Cancel();
                try
                {
                    await host.WaitAsync(Timeout);
                    if (!graceful || ((Task<ShutdownResult>)host).Result != ShutdownResult.Drained)
                        throw new InvalidOperationException("Wrong stop result");
                }
                catch (OperationCanceledException error) when (!graceful && error.CancellationToken == stop.Token) { }
                if (listener.SafeHandle.IsClosed || listener.Blocking == nonblocking)
                    throw new InvalidOperationException("Borrowed listener changed");
            }
        }
        Console.WriteLine("Eight borrowed listener runs passed");
    }
}
