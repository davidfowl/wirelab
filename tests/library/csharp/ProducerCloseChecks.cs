using System.Net;
using System.Net.Sockets;
using Http11;
using Simulation;

static class ProducerCloseChecks
{
    enum Failure { Throw, Short, Cancel, ThrowAtDeadline }

    public static async Task Check()
    {
        foreach (var failure in Enum.GetValues<Failure>())
        {
            await Run(hosted: false, failure);
            await Run(hosted: true, failure);
        }
        Console.WriteLine("Producer failure: exact prefix, no successor, one failure, hosted EOF and caller ownership passed.");
    }

    static async Task Run(bool hosted, Failure mode)
    {
        bool chunked = mode != Failure.Short;
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        var token = limit.Token;
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var client = new TcpClient { NoDelay = true };
        await client.ConnectAsync((IPEndPoint)listener.LocalEndpoint, token);
        using var peer = client.GetStream();
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var failure = new IOException("Producer stopped after its first write");
        var clock = mode == Failure.ThrowAtDeadline ? new ManualClock { HoldTimers = true } : null;
        var metrics = new ServerMetrics();
        var options = new ServerOptions
        {
            TimeProvider = clock ?? TimeProvider.System,
            Metrics = metrics,
            MaxConnections = 1,
            ShutdownTimeout = TimeSpan.FromSeconds(2)
        };
        int calls = 0;
        ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken _)
        {
            Interlocked.Increment(ref calls);
            return ValueTask.FromResult(HttpResponse.Stream(async (body, cancellation) =>
            {
                await body.WriteAsync(1, span => { span[0] = (byte)'a'; return 1; });
                await release.Task.WaitAsync(cancellation);
                // #193. The outcome changes at expiry. A delayed timer still
                // leaves the ordinary producer exception and #53 drain intact.
                clock?.Advance(options.WriteTimeout);
                if (mode is Failure.Throw or Failure.ThrowAtDeadline) throw failure;
                if (mode == Failure.Cancel) throw new OperationCanceledException();
                // Return short of the declared length in the fixed case.
            }, chunked ? null : 3));
        }

        using var stop = CancellationTokenSource.CreateLinkedTokenSource(token);
        using var accepted = hosted ? null : await listener.AcceptTcpClientAsync(token);
        using var borrowed = accepted?.GetStream();
        var host = hosted ? HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token) : null;
        var direct = hosted ? null : HttpServer.ServeConnectionAsync(borrowed!, options, Handle, token);
        try
        {
            await peer.WriteAsync("GET / HTTP/1.1\r\nHost: a\r\n\r\n"u8.ToArray(), token);
            var start = "HTTP/1.1 200 OK\r\nDate: "u8.ToArray();
            var tail = chunked ? "\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n"u8.ToArray()
                               : "\r\nContent-Length: 3\r\n\r\na"u8.ToArray();
            var prefix = new byte[start.Length + 29 + tail.Length];
            await peer.ReadExactlyAsync(prefix, token);
            if (!prefix.AsSpan().StartsWith(start) || !prefix.AsSpan().EndsWith(tail))
                throw new InvalidDataException("Wrong committed response prefix");

            // #53. The server has finished reading the request and is suspended
            // in the producer. A single send of both requests can hide the reset
            // by putting the successor in the HTTP buffer instead of the socket.
            var next = "GET /next HTTP/1.1\r\nHost: a\r\n\r\n"u8.ToArray();
            await peer.WriteAsync(next, token);
            release.SetResult();
            if (hosted)
            {
                if (await peer.ReadAsync(prefix, token) != 0)
                    throw new InvalidDataException("Unexpected suffix or successor response");
                // Leave the send side open to exercise the drain budget, except
                // when the manual clock holds every timer, including that one.
                if (clock != null) client.Client.Shutdown(SocketShutdown.Send);
                stop.Cancel();
                if (await host!.WaitAsync(token) != ShutdownResult.Drained)
                    throw new InvalidOperationException("Failed to retire connection");
            }
            else
            {
                try
                {
                    await direct!.WaitAsync(token);
                    throw new InvalidOperationException("Producer failure disappeared");
                }
                catch (IOException e) when (mode == Failure.Short ||
                    (mode is Failure.Throw or Failure.ThrowAtDeadline && ReferenceEquals(e.InnerException, failure))) { }
                catch (OperationCanceledException) when (mode == Failure.Cancel && !token.IsCancellationRequested) { }
                var pending = new byte[next.Length];
                await borrowed!.ReadExactlyAsync(pending, token);
                if (!pending.AsSpan().SequenceEqual(next)) throw new InvalidDataException("Caller input consumed");
                accepted!.Client.Shutdown(SocketShutdown.Send);
                if (await peer.ReadAsync(prefix, token) != 0) throw new InvalidDataException("Unexpected suffix");
            }
            if (calls != 1) throw new InvalidOperationException("Successor ran");
            var expected = clock == null ? ExchangeOutcome.ApplicationFailed : ExchangeOutcome.ResponseTimeout;
            foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
                if (metrics[outcome] != (outcome == expected ? 1 : 0))
                    throw new InvalidOperationException($"Wrong {outcome} count");
        }
        finally
        {
            release.TrySetResult();
            stop.Cancel();
        }
    }
}
