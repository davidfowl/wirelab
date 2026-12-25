using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

static class Loopback
{
    enum Ending { Complete, Truncated, ReturnEarly }

    public static async Task RunAsync()
    {
        foreach (bool chunked in new[] { false, true })
            foreach (var ending in Enum.GetValues<Ending>())
                await ExchangeAsync(chunked, ending);
        Console.WriteLine("Duplex TCP passed 6 exchanges, including fixed and chunked reuse");
    }

    static async Task ExchangeAsync(bool chunked, Ending ending)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var token = timeout.Token;
        using var stop = new CancellationTokenSource();
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        int calls = 0;
        bool producerReturned = false;
        var flushed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);

        void Check(bool ok, string reason)
        {
            if (!ok) throw new InvalidDataException($"Chunked={chunked}, ending={ending}. {reason}");
        }

        async ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken cancellation)
        {
            if (++calls == 2)
            {
                Check(request.Path == "/next" && producerReturned, "Unexpected successor");
                return new HttpResponse(204);
            }

            var prefix = new byte[1];
            Check(await body.ReadAsync(prefix) == 1 && prefix[0] == 'a', "Missing prefix");
            var response = HttpResponse.Duplex(async (input, output, _) =>
            {
                Check(input.ContentLength == (chunked ? null : 2), "Lost the original length");
                try
                {
                    await body.ReadAsync(prefix);
                    throw new InvalidDataException("The old reader still owns the request");
                }
                catch (ObjectDisposedException) { }

                // The peer withholds b until it receives a. Awaiting this read
                // before writing would stall both ends of the connection.
                var suffix = new byte[1];
                var read = ending == Ending.ReturnEarly ? default : input.ReadAsync(suffix);
                Check(ending == Ending.ReturnEarly || !read.IsCompleted, "Expected a pending read");
                await output.WriteAsync(prefix);
                await output.FlushAsync();
                flushed.SetResult();
                if (ending == Ending.ReturnEarly)
                {
                    producerReturned = true;
                    return;
                }
                try
                {
                    Check(await read == 1 && suffix[0] == 'b', "Missing suffix");
                    await input.DrainAsync();
                }
                catch (IOException e) when (ending == Ending.Truncated && e.InnerException is EndOfStreamException)
                {
                    // At af9426a the zero was suppressed but the peer still
                    // received "after". Neither operation may now reach it.
                    try
                    {
                        await output.WriteAsync("after"u8.ToArray());
                        throw new InvalidOperationException("Write accepted after failed read");
                    }
                    catch (IOException) { }
                    try
                    {
                        await output.FlushAsync();
                        throw new InvalidOperationException("Flush accepted after failed read");
                    }
                    catch (IOException) { }
                    producerReturned = true;
                    return;
                }
                Check(ending == Ending.Complete && input.IsComplete, "Unexpected completion");
                Check(input.Trailers.Count == (chunked ? 1 : 0), "Wrong trailer count");
                if (chunked) Check(input.Trailers[0] == new HttpField("x-end", "yes"), "Wrong trailer");
                await output.WriteAsync(suffix);
                producerReturned = true;
            });
            response.Trailers.Add(new("X-Complete", "yes"));
            return response;
        }

        var metrics = new ServerMetrics();
        var settings = new ServerOptions { MaxConnections = 1, Metrics = metrics };
        var serving = HttpServer.ListenGracefullyAsync(listener.Server, settings, Handle, stop.Token);
        try
        {
            using var peer = new TcpClient();
            await peer.ConnectAsync((IPEndPoint)listener.LocalEndpoint, token);
            var stream = peer.GetStream();

            ValueTask Send(string bytes) => stream.WriteAsync(Encoding.ASCII.GetBytes(bytes), token);

            async Task Expect(string bytes)
            {
                var data = new byte[bytes.Length];
                await stream.ReadExactlyAsync(data, token);
                Check(Encoding.ASCII.GetString(data) == bytes, $"Expected {bytes}, saw {Encoding.ASCII.GetString(data)}");
            }

            async Task Date()
            {
                var data = new byte[29];
                await stream.ReadExactlyAsync(data, token);
                Check(DateTimeOffset.TryParseExact(Encoding.ASCII.GetString(data), "R", CultureInfo.InvariantCulture,
                    DateTimeStyles.None, out _), "Expected an HTTP date");
            }

            const string post = "POST / HTTP/1.1\r\nHost: test\r\nExpect: 100-continue\r\nConnection: TE\r\nTE: trailers\r\n";
            const string next = "GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";
            await Send(post + (chunked ? "Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n" : "Content-Length: 2\r\n\r\n"));
            await Expect("HTTP/1.1 100 Continue\r\n\r\n");
            await Send(chunked ? "1\r\na\r\n" : "a");
            await Expect("HTTP/1.1 200 OK\r\nDate: ");
            await Date();
            await Expect("\r\nTransfer-Encoding: chunked\r\nTrailer: X-Complete\r\n\r\n1\r\na\r\n");
            if (ending == Ending.Complete)
            {
                await Send((chunked ? "1\r\nb\r\n0\r\nX-End: yes\r\n\r\n" : "b") + next);
                await Expect("1\r\nb\r\n0\r\nX-Complete: yes\r\n\r\nHTTP/1.1 204 \r\nDate: ");
                await Date();
                await Expect("\r\nConnection: close\r\n\r\n");
            }
            else if (ending == Ending.Truncated)
            {
                // RFC 9112 §7.1 requires the empty line even after the last trailer.
                if (chunked) await Send("1\r\nb\r\n0\r\nX-End: yes\r\n");
                // The first chunk can arrive before the server's flush returns.
                // Ending input then would fail that flush, not the pending read.
                await flushed.Task.WaitAsync(token);
                peer.Client.Shutdown(SocketShutdown.Send);
            }
            // An early return must close without waiting for more upload bytes.
            Check(await stream.ReadAsync(new byte[1], token) == 0, "Unexpected bytes before EOF");
        }
        finally
        {
            stop.Cancel();
            Check(await serving.WaitAsync(token) == ShutdownResult.Drained, "Listener did not drain");
        }
        var expected = ending switch
        {
            Ending.Complete => ExchangeOutcome.Completed,
            Ending.Truncated => ExchangeOutcome.Rejected,
            _ => ExchangeOutcome.ApplicationFailed
        };
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            Check(metrics[outcome] == (outcome == expected ? calls : 0), $"Wrong {outcome} count");
        Check(producerReturned && calls == (ending == Ending.Complete ? 2 : 1), "Wrong dispatch or producer outcome");
    }
}
