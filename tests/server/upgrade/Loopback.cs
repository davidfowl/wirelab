using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

internal static class Loopback
{
    enum Ending { Complete, Truncated, AcceptEarly }

    public static async Task Check()
    {
        foreach (var ending in Enum.GetValues<Ending>()) await Exchange(ending);
        Console.WriteLine("Upgrade TCP passed a complete POST, truncated trailers and premature acceptance");
    }

    static async Task Exchange(Ending ending)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var token = timeout.Token;
        using var stop = new CancellationTokenSource();
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();

        // After the 101 even a well-formed GET belongs to the new protocol.
        byte[] opaque = [.. "GET /opaque HTTP/1.1\r\nHost: test\r\n\r\n"u8, 0, 255];
        int calls = 0, owners = 0;
        var pending = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);

        void Require(bool ok, string reason)
        {
            if (!ok) throw new InvalidDataException($"{ending}: {reason}");
        }

        async ValueTask Echo(ServerHandoff channel, CancellationToken cancellation)
        {
            owners++;
            var received = new byte[opaque.Length];
            int offset = 0;
            while (offset < received.Length)
            {
                int count = await channel.ReadAsync(received.AsMemory(offset));
                Require(count > 0, "Missing protocol bytes");
                offset += count;
            }
            await channel.WriteAsync(received);
            await channel.FlushAsync();
        }

        async ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken cancellation)
        {
            calls++;
            Require(request.Method == "POST" && request.UpgradeProtocol == "chat/Ab", "Missing offer");
            var first = new byte[1];
            Require(await body.ReadAsync(first) == 1 && first[0] == 'a', "Missing upload");
            Require(!body.IsComplete, "Published completion before the trailers");
            if (ending == Ending.AcceptEarly)
            {
                pending.SetResult();
                return HttpResponse.AcceptUpgrade(Echo);
            }

            // RFC 9112 §7.1. The zero chunk and a trailer line still need
            // the empty line. Tell the peer when we are waiting for it.
            var drain = body.DrainAsync();
            Require(!drain.IsCompleted, "Drain finished without the trailer terminator");
            pending.SetResult();
            await drain;
            Require(body.IsComplete && body.Trailers.Count == 1 &&
                body.Trailers[0] == new HttpField("x-end", "yes"), "Missing trailer");
            var response = HttpResponse.AcceptUpgrade(Echo);
            response.Headers.Add(new("X-Received", body.Trailers[0].Value));
            return response;
        }

        var settings = new ServerOptions
        {
            MaxConnections = 1, Metrics = new ServerMetrics(), UpgradeProtocol = "chat/Ab",
            UpgradeMethods = ["POST"], AllowUpgradeWithBody = true
        };
        var serving = HttpServer.ListenGracefullyAsync(listener.Server, settings, Handle, stop.Token);
        try
        {
            using var client = new TcpClient();
            await client.ConnectAsync((IPEndPoint)listener.LocalEndpoint, token);
            var peer = client.GetStream();

            async Task Expect(string text)
            {
                var received = new byte[text.Length];
                await peer.ReadExactlyAsync(received, token);
                Require(Encoding.ASCII.GetString(received) == text, $"Unexpected bytes for {text}");
            }

            const string post = "POST /chat HTTP/1.1\r\nHost: test\r\nConnection: Upgrade\r\nUpgrade: chat/Ab\r\n" +
                "Expect: 100-continue\r\nTransfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n";
            await peer.WriteAsync(Encoding.ASCII.GetBytes(post), token);
            // RFC 9110 §7.8. Withhold the upload until the server grants it.
            await Expect("HTTP/1.1 100 Continue\r\n\r\n");
            await peer.WriteAsync("1\r\na\r\n0\r\nX-End: yes\r\n"u8.ToArray(), token);
            await pending.Task.WaitAsync(token);
            if (ending != Ending.AcceptEarly)
                Require(!peer.DataAvailable && Volatile.Read(ref owners) == 0, "Early protocol switch");

            if (ending == Ending.Complete)
            {
                await peer.WriteAsync("\r\n"u8.ToArray(), token);
                await Expect("HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\n" +
                    "Upgrade: chat/Ab\r\nX-Received: yes\r\n\r\n");
                await peer.WriteAsync(opaque, token);
                var echo = new byte[opaque.Length];
                await peer.ReadExactlyAsync(echo, token);
                Require(echo.AsSpan().SequenceEqual(opaque), "Lost or misrouted protocol bytes");
            }
            else
            {
                if (ending == Ending.Truncated) client.Client.Shutdown(SocketShutdown.Send);
                await Expect(ending == Ending.Truncated ? "HTTP/1.1 400 \r\nDate: " : "HTTP/1.1 500 \r\nDate: ");
                var date = new byte[29];
                await peer.ReadExactlyAsync(date, token);
                Require(DateTimeOffset.TryParseExact(Encoding.ASCII.GetString(date), "R", CultureInfo.InvariantCulture,
                    DateTimeStyles.None, out _), "Invalid Date");
                await Expect("\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
            }
            Require(await peer.ReadAsync(new byte[1], token) == 0, "Unexpected bytes before EOF");
        }
        finally
        {
            stop.Cancel();
            Require(await serving.WaitAsync(token) == ShutdownResult.Drained, "Listener did not drain");
        }

        Require(calls == 1 && owners == (ending == Ending.Complete ? 1 : 0), "Wrong HTTP or protocol owner count");
        var expected = ending switch
        {
            Ending.Complete => ExchangeOutcome.Completed,
            Ending.Truncated => ExchangeOutcome.Rejected,
            _ => ExchangeOutcome.ApplicationFailed
        };
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            Require(settings.Metrics[outcome] == (outcome == expected ? 1 : 0), $"Wrong {outcome} count");
    }
}
