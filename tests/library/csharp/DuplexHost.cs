using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

// Test-only host for tests/library/duplex.py. The Rattle host in
// src/rattle/checks/duplex.rs and the Blood host in
// tests/library/blood/duplex.blood serve the same routes.
static class DuplexHost
{
    static readonly ServerMetrics Metrics = new();

    // How the earlier exchanges ended. This request is not counted yet.
    static HttpResponse Outcomes() => new(200, Encoding.ASCII.GetBytes(string.Join(' ',
        new[] { ExchangeOutcome.Completed, ExchangeOutcome.Rejected, ExchangeOutcome.ApplicationFailed,
            ExchangeOutcome.TransportFailed, ExchangeOutcome.BodyTimeout, ExchangeOutcome.ResponseTimeout }
        .Select(outcome => Metrics[outcome]))));

    static readonly CancellationTokenSource Stop = new();

    public static async Task Listen(int port, string mode)
    {
        var limit = TimeSpan.FromMilliseconds(600);
        var options = new ServerOptions { MaxBodyBytes = 16 << 20, Metrics = Metrics };
        if (mode == "body") options = options with { BodyTimeout = limit };
        if (mode == "write") options = options with { WriteTimeout = limit };
        using var listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        Console.WriteLine("ready");
        if (mode == "buffered")
        {
            // A buffered handler has no reader to lend.
            await HttpServer.ListenAsync(listener.Server, options, (request, _) => ValueTask.FromResult(
                request.Path == "/outcomes" ? Outcomes()
                : HttpResponse.Duplex(async (_, output, _) => await output.WriteAsync("never"u8.ToArray()))));
            return;
        }
        if (mode == "expire")
        {
            // GET /stop starts a stop whose grace period is short. Then the host exits.
            var ended = await HttpServer.ListenGracefullyAsync(listener.Server, options with { ShutdownTimeout = limit }, Handle, Stop.Token);
            if (ended != ShutdownResult.TimedOut || Metrics[ExchangeOutcome.Cancelled] != 1)
                throw new InvalidOperationException($"{ended} with {Metrics[ExchangeOutcome.Cancelled]} cut off");
            return;
        }
        await HttpServer.ListenAsync(listener.Server, options, Handle);
    }

    static async ValueTask Send(HttpResponseBody output, ReadOnlyMemory<byte> bytes)
    {
        if (bytes.IsEmpty) return;
        await output.WriteAsync(bytes);
        await output.FlushAsync();
    }

    // Send each part of the upload back as it arrives, then the number of
    // request trailers. After a failed read a write must be refused.
    static async ValueTask Echo(HttpRequestBody input, HttpResponseBody output, byte[] first)
    {
        await Send(output, first);
        var block = new byte[4096];
        while (true)
        {
            int count;
            try { count = await input.ReadAsync(block); }
            catch (IOException)
            {
                try { await Send(output, "late"u8.ToArray()); }
                catch (IOException) { return; }
                throw new InvalidOperationException("Write accepted after a failed read");
            }
            if (count == 0) break;
            await Send(output, block.AsMemory(0, count));
        }
        await Send(output, Encoding.ASCII.GetBytes($"end:{input.Trailers.Count}"));
    }

    static async ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken token)
    {
        string path = request.Path;
        if (path == "/next") return new HttpResponse(204);
        if (path == "/outcomes") return Outcomes();
        if (path == "/stop") Stop.Cancel();
        byte[] first = [];
        if (path == "/first")
        {
            // The producer resumes after this byte, with the same length.
            first = new byte[1];
            if (await body.ReadAsync(first) != 1) return new HttpResponse(400);
        }
        if (path == "/take")
        {
            // One second of upload time is earned before the transfer (#101).
            var taken = new byte[65_536];
            for (int got = 0; got < taken.Length;)
            {
                int count = await body.ReadAsync(taken.AsMemory(got));
                if (count == 0) return new HttpResponse(400);
                got += count;
            }
        }
        int? length = body.ContentLength;
        var response = HttpResponse.Duplex(async (input, output, _) =>
        {
            if (input.ContentLength != length) throw new InvalidDataException("Lost the original length");
            switch (path)
            {
                case "/early":
                    // Stop after one byte. The rest of the upload stays unread.
                    var one = new byte[1];
                    if (await input.ReadAsync(one) != 1) throw new InvalidDataException();
                    await Send(output, one);
                    return;
                case "/fail":
                    await input.DrainAsync();
                    await Send(output, "a"u8.ToArray());
                    throw new InvalidDataException("Producer failed");
                case "/ahead":
                    // The peer holds its upload back until this arrives.
                    await Send(output, "a"u8.ToArray());
                    await input.DrainAsync();
                    await Send(output, "b"u8.ToArray());
                    return;
            }
            await Echo(input, output, first);
        }, path == "/status" ? 204 : 200);
        response.Trailers.Add(new("X-Complete", "yes"));
        if (path == "/hint")
            return HttpResponse.EarlyHints("</style.css>; rel=preload; as=style", _ => ValueTask.FromResult(response));
        return response;
    }
}
