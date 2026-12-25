using Http11;
using System.Net;
using System.Net.Sockets;

internal static class ExpiredDrain
{
    static readonly TimeSpan Timeout = TimeSpan.FromSeconds(10);

    internal static async Task Check()
    {
        foreach (bool blocking in new[] { true, false })
        foreach (bool streaming in new[] { false, true })
            await Recover(blocking, streaming);
        Console.WriteLine("Four expired drains preserved the queued upload");
    }

    static async Task Recover(bool blocking, bool streaming)
    {
        using var listener = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        listener.Bind(new IPEndPoint(IPAddress.Loopback, 0));
        listener.Listen();
        listener.Blocking = blocking;
        var endpoint = (IPEndPoint)listener.LocalEndPoint!;
        var budget = new RequestBodyBudget(3);
        var metrics = new ServerMetrics();
        var options = new ServerOptions { MaxConnections = 1, MaxBodyBytes = 3, BodyBudget = budget, Metrics = metrics };
        var brief = options with { ShutdownTimeout = TimeSpan.FromMilliseconds(150) };

        int calls = 0;
        RequestHandler buffered = (_, _) =>
        {
            calls++;
            return ValueTask.FromResult(new HttpResponse(500));
        };
        StreamingRequestHandler pull = async (_, body, _) =>
        {
            calls++;
            await body.DrainAsync();
            return new HttpResponse(500);
        };
        using var stop = new CancellationTokenSource();
        var first = streaming ? HttpServer.ListenGracefullyAsync(listener, brief, pull, stop.Token)
                              : HttpServer.ListenGracefullyAsync(listener, brief, buffered, stop.Token);

        // Hold the only slot past its grant. The next connection must still
        // be in the kernel queue when we stop, outside the accept race.
        using var stalled = new TcpClient();
        await stalled.ConnectAsync(endpoint).WaitAsync(Timeout);
        var input = stalled.GetStream();
        input.Write("POST /old HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\nExpect: 100-continue\r\n\r\nx"u8);
        byte[] grant = new byte["HTTP/1.1 100 Continue\r\n\r\n"u8.Length];
        await input.ReadExactlyAsync(grant).AsTask().WaitAsync(Timeout);
        if (!grant.AsSpan().SequenceEqual("HTTP/1.1 100 Continue\r\n\r\n"u8) || budget.Available != (streaming ? 3 : 0))
            throw new InvalidDataException("Wrong grant or initial reservation");

        using var queued = new TcpClient();
        await queued.ConnectAsync(endpoint).WaitAsync(Timeout);
        queued.GetStream().Write("POST /queued HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n"u8);
        queued.GetStream().Write("Connection: close\r\n\r\n3\r\nabc\r\n0\r\n\r\n"u8);
        if (!listener.Poll(0, SelectMode.SelectRead)) throw new InvalidOperationException("No queued upload");
        stop.Cancel();
        if (await first.WaitAsync(Timeout) != ShutdownResult.TimedOut || calls != (streaming ? 1 : 0))
            throw new InvalidOperationException("Expected only the streaming handler to start before expiry");
        CheckState(0);

        // Neither failed validation nor an already-cancelled start can take
        // the queued connection from the replacement server.
        try
        {
            await HttpServer.ListenGracefullyAsync(listener, options with { MaxBodyBytes = 4 }, buffered, stop.Token);
            throw new InvalidOperationException("Accepted an undersized body budget");
        }
        catch (ArgumentOutOfRangeException error) when (error.ParamName == nameof(ServerOptions.BodyBudget)) { }
        if (await HttpServer.ListenGracefullyAsync(listener, options, pull, stop.Token).WaitAsync(Timeout) != ShutdownResult.Drained)
            throw new InvalidOperationException("Pre-cancelled graceful start did not drain");
        try
        {
            await HttpServer.ListenAsync(listener, options, buffered, stop.Token).WaitAsync(Timeout);
            throw new InvalidOperationException("Pre-cancelled immediate start succeeded");
        }
        catch (OperationCanceledException error) when (error.CancellationToken == stop.Token) { }
        if (!listener.Poll(0, SelectMode.SelectRead)) throw new InvalidOperationException("Lost queued upload");

        await Replace(listener, options, queued, streaming: !streaming);
        CheckState(1);

        void CheckState(int completed)
        {
            if (listener.SafeHandle.IsClosed || listener.Blocking != blocking || budget.Available != budget.Capacity)
                throw new InvalidOperationException("Listener changed or upload reservation leaked");
            foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            {
                int expected = outcome == ExchangeOutcome.Cancelled ? 1 : outcome == ExchangeOutcome.Completed ? completed : 0;
                if (metrics[outcome] != expected)
                    throw new InvalidOperationException($"{outcome}: expected {expected}, got {metrics[outcome]}");
            }
        }
    }

    static async Task Replace(Socket listener, ServerOptions options, TcpClient queued, bool streaming)
    {
        int calls = 0;
        HttpResponse Echo(HttpRequest request, ReadOnlyMemory<byte> bytes)
        {
            calls++;
            if (request.Path != "/queued" || !bytes.Span.SequenceEqual("abc"u8))
                throw new InvalidDataException("Wrong queued upload");
            return new HttpResponse(200, "new:abc"u8.ToArray());
        }

        RequestHandler buffered = (request, _) => ValueTask.FromResult(Echo(request, request.Body));
        StreamingRequestHandler pull = async (request, body, _) =>
        {
            byte[] bytes = new byte[4]; // Allow a final read to consume the zero chunk.
            int total = 0, n;
            while ((n = await body.ReadAsync(bytes.AsMemory(total))) != 0) total += n;
            if (!body.IsComplete) throw new InvalidDataException("Missing chunk terminator");
            return Echo(request, bytes.AsMemory(0, total));
        };
        using var stop = new CancellationTokenSource();
        var second = streaming ? HttpServer.ListenGracefullyAsync(listener, options, pull, stop.Token)
                               : HttpServer.ListenGracefullyAsync(listener, options, buffered, stop.Token);
        using var reader = new StreamReader(queued.GetStream());
        string reply = await reader.ReadToEndAsync().WaitAsync(Timeout);
        if (!reply.StartsWith("HTTP/1.1 200 OK\r\n") || !reply.EndsWith("Content-Length: 7\r\n\r\nnew:abc"))
            throw new InvalidDataException(reply);
        queued.Close();
        stop.Cancel();
        if (await second.WaitAsync(Timeout) != ShutdownResult.Drained || calls != 1)
            throw new InvalidOperationException("Replacement did not serve the queued upload exactly once");
    }
}
