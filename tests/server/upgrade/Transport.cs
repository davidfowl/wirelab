using System.Text;
using Http11;

internal static class Transport
{
    const string Offer = "POST /chat HTTP/1.1\r\nHost: example.org\r\nConnection: Upgrade\r\nUpgrade: chat\r\n";
    const string Expect = "Expect: 100-continue\r\n";
    const string Fixed = "Content-Length: 3\r\n\r\n";
    const string Chunks = "Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n";
    const string Data = "a\0b";
    const string Encoded = "1;id=1\r\na\r\n2\r\n\0b\r\n0\r\nX-End: yes\r\n\r\n";
    const string Next = "GET /next HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n\r\n";
    const string Opaque = Next + "\0\u00ff";
    const string Grant = "HTTP/1.1 100 Continue\r\n\r\n";
    const string Switching = "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: chat\r\n\r\n";

    static readonly ServerOptions Enabled = new()
    {
        UpgradeProtocol = "chat", UpgradeMethods = ["GET", "POST"], AllowUpgradeWithBody = true
    };

    // Split once at every input boundary, including inside the opaque prefix.
    sealed class Peer(string input, int cut = int.MaxValue, string? failFlush = null)
        : TestConnection(Encoding.Latin1.GetBytes(input))
    {
        readonly int bodyStart = input.IndexOf("\r\n\r\n", StringComparison.Ordinal) + 4;
        readonly bool needsGrant = input.Contains(Expect, StringComparison.Ordinal);
        int fetched, remaining = cut;
        public string Output => Encoding.Latin1.GetString(output.WrittenSpan);
        public string Flushed { get; private set; } = "";

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            token.ThrowIfCancellationRequested();
            if (needsGrant && fetched >= bodyStart && !Flushed.StartsWith(Grant, StringComparison.Ordinal))
                throw new InvalidOperationException("The next read cannot start before flushing 100");
            if (remaining > 0) buffer = buffer[..Math.Min(remaining, buffer.Length)];
            int count = Read(buffer.Span);
            fetched += count;
            if (remaining > 0) remaining -= count;
            return new(count);
        }

        public override async Task FlushAsync(CancellationToken token)
        {
            await Task.Yield();
            token.ThrowIfCancellationRequested();
            if (Output == failFlush) throw new IOException("Failed handshake flush");
            Flushed = Output;
        }
    }

    static async Task Accept(string input, int cut, bool stream, bool chunks, bool expect)
    {
        using var peer = new Peer(input, cut);
        string expected = (expect ? Grant : "") + Switching;
        int calls = 0, owners = 0;

        async ValueTask Own(ServerHandoff channel, CancellationToken token)
        {
            owners++;
            if (peer.Flushed != expected) throw new InvalidDataException("Owner before flushed 101");
            byte[] bytes = new byte[Opaque.Length];
            int used = 0;
            while (used < bytes.Length)
            {
                int n = await channel.ReadAsync(bytes.AsMemory(used));
                if (n == 0) throw new EndOfStreamException();
                used += n;
            }
            if (Encoding.Latin1.GetString(bytes) != Opaque || await channel.ReadAsync(bytes) != 0)
                throw new InvalidDataException("Incorrect protocol bytes");
        }

        HttpResponse Reply(HttpRequest request, ReadOnlyMemory<byte> body, IReadOnlyList<HttpField> trailers)
        {
            calls++;
            if (request.UpgradeProtocol != "chat" || !body.Span.SequenceEqual("a\0b"u8) ||
                (chunks ? trailers is not [{ Name: "x-end", Value: "yes" }] : trailers.Count != 0))
                throw new InvalidDataException("Offer, body or trailers");
            return HttpResponse.AcceptUpgrade(Own);
        }

        if (stream)
        {
            await HttpServer.ServeConnectionAsync(peer, Enabled, async (request, body, _) =>
            {
                var bytes = new byte[Data.Length + 1];
                int used = 0;
                int n;
                while ((n = await body.ReadAsync(bytes.AsMemory(used))) != 0) used += n;
                return Reply(request, bytes.AsMemory(0, used), body.Trailers);
            });
        }
        else
        {
            await HttpServer.ServeConnectionAsync(peer, Enabled, (request, _) =>
                ValueTask.FromResult(Reply(request, request.Body, request.Trailers)));
        }
        if (peer.Output != expected || calls != 1 || owners != 1)
            throw new InvalidDataException($"stream={stream}, chunks={chunks}, expect={expect}, cut={cut}: {peer.Output}");
    }

    static async Task Decline(bool stream)
    {
        using var peer = new Peer(Offer + Chunks + Encoded + Next);
        var paths = new List<string>();
        HttpResponse Reply(HttpRequest request)
        {
            paths.Add(request.Path);
            return new(request.UpgradeProtocol == "chat" ? 403 : 200);
        }

        if (stream)
            await HttpServer.ServeConnectionAsync(peer, Enabled, async (request, body, _) =>
            {
                await body.DrainAsync();
                return Reply(request);
            });
        else
            await HttpServer.ServeConnectionAsync(peer, Enabled, (request, _) => ValueTask.FromResult(Reply(request)));
        var replies = peer.Output.Split("HTTP/1.1 ");
        if (paths is not ["/chat", "/next"] || replies.Length != 3 ||
            !replies[1].StartsWith("403 ") || !replies[2].StartsWith("200 "))
            throw new InvalidDataException($"Declined upgrade lost HTTP successor: {peer.Output}");
    }

    static async Task Stop(string upload, bool stream, int status, int read = -1)
    {
        using var peer = new Peer(Offer + Expect + upload);
        int calls = 0, owners = 0;
        HttpResponse Attempt()
        {
            calls++;
            return HttpResponse.AcceptUpgrade((_, _) => { owners++; return ValueTask.CompletedTask; });
        }

        if (stream)
            await HttpServer.ServeConnectionAsync(peer, Enabled, async (_, body, _) =>
            {
                if (read < 0)
                {
                    // Swallowing a framing failure must not make the request complete.
                    try { await body.DrainAsync(); } catch (IOException) { }
                }
                else if (read > 0)
                    await body.ReadAsync(new byte[read]);
                return Attempt();
            });
        else
            await HttpServer.ServeConnectionAsync(peer, Enabled, (_, _) => ValueTask.FromResult(Attempt()));

        if (calls != (stream ? 1 : 0) || owners != 0 || !ClosingError(peer.Output, status))
            throw new InvalidDataException($"Unexpected switch on incomplete input: {peer.Output}");
    }

    static bool ClosingError(string output, int status) =>
        output.StartsWith(Grant + $"HTTP/1.1 {status} ", StringComparison.Ordinal) &&
        output.EndsWith("\r\nConnection: close\r\nContent-Length: 0\r\n\r\n", StringComparison.Ordinal) &&
        output.Split("HTTP/1.1 ").Length == 3;

    // RFC 9110 §§7.8, 15.5.14. The offer and grant precede knowledge of
    // the chunked length. The second chunk can still exceed our local limit.
    static async Task Quota(string input, int cut, int limit)
    {
        using var peer = new Peer(input, cut);
        var metrics = new ServerMetrics();
        var options = Enabled with { MaxBodyBytes = limit, Metrics = metrics };
        int attempts = 0, owners = 0;
        bool failed = false, complete = false;
        await HttpServer.ServeConnectionAsync(peer, options, async (request, body, _) =>
        {
            var first = new byte[1];
            if (request.UpgradeProtocol != "chat" || await body.ReadAsync(first) != 1 || first[0] != 'a')
                throw new InvalidDataException("Expected a protocol offer and the first chunk");
            try { await body.DrainAsync(); }
            catch (IOException) { failed = true; }
            complete = body.IsComplete;
            attempts++;
            return HttpResponse.AcceptUpgrade((_, _) => { owners++; return ValueTask.CompletedTask; });
        });

        bool allowed = limit == Data.Length;
        var outcome = allowed ? ExchangeOutcome.Completed : ExchangeOutcome.Rejected;
        bool reply = allowed ? peer.Output == Grant + Switching : ClosingError(peer.Output, 413);
        if (!reply || attempts != 1 || owners != (allowed ? 1 : 0) ||
            failed == allowed || complete != allowed || metrics[outcome] != 1)
            throw new InvalidDataException($"Upload limit={limit}, cut={cut}, owners={owners}: {peer.Output}");
    }

    static async Task FlushFailure(bool stream, bool grant)
    {
        string head = Offer + Expect + Fixed;
        string stopAt = grant ? Grant : Grant + Switching;
        using var peer = new Peer(head + Data + Opaque, head.Length, failFlush: stopAt);
        int calls = 0, owners = 0;
        HttpResponse Accept() => HttpResponse.AcceptUpgrade((_, _) =>
        {
            owners++;
            return ValueTask.CompletedTask;
        });

        try
        {
            if (stream)
                await HttpServer.ServeConnectionAsync(peer, Enabled, async (_, body, _) =>
                {
                    calls++;
                    await body.DrainAsync();
                    return Accept();
                });
            else
                await HttpServer.ServeConnectionAsync(peer, Enabled, (_, _) =>
                {
                    calls++;
                    return ValueTask.FromResult(Accept());
                });
            throw new InvalidOperationException("Missing flush failure");
        }
        catch (IOException) when (owners == 0 && calls == (grant ? 0 : 1) && peer.Output == stopAt) { }
    }

    public static async Task Check()
    {
        int schedules = 0;
        foreach (bool stream in new[] { false, true })
        {
            foreach (bool chunks in new[] { false, true })
            foreach (bool expect in new[] { false, true })
            {
                string input = Offer + (expect ? Expect : "") + (chunks ? Chunks + Encoded : Fixed + Data) + Opaque;
                for (int cut = 1; cut <= input.Length; cut++)
                {
                    await Accept(input, cut, stream, chunks, expect);
                    schedules++;
                }
            }

            await Decline(stream);
            await FlushFailure(stream, grant: true);
            await FlushFailure(stream, grant: false);
            await Stop(Chunks + "0\r\nUpgrade: chat\r\n\r\n" + Next, stream, 400);
            // RFC 9112 §§7.1 and 8. A zero chunk starts the trailer section.
            foreach (string upload in new[] { Fixed + "ab", Chunks + "0\r\n", Chunks + Encoded[..^1] })
                await Stop(upload, stream, 400);
        }

        await Stop(Fixed + Data + Next, true, 500, read: 0);
        await Stop(Fixed + Data + Next, true, 500, read: 2);
        await Stop(Chunks + "3\r\na\0b\r\n0\r\n\r\n" + Next, true, 500, read: 3);
        const string uploadWithOffer = Offer + Expect + Chunks + Encoded + Opaque;
        for (int cut = 1; cut <= uploadWithOffer.Length; cut++)
        {
            await Quota(uploadWithOffer, cut, Data.Length - 1);
            await Quota(uploadWithOffer, cut, Data.Length);
        }
        Console.WriteLine($"Upgrade passed {schedules} split schedules, {2 * uploadWithOffer.Length} quota schedules, 2 declines, 2 forbidden trailers, 6 truncated uploads, 3 incomplete reads and 4 failed flushes");
    }
}
