using System.Diagnostics;
using Http11;

namespace Simulation;

// Whole connections with no socket and no waiting. The test owns the bytes,
// where they split and the time. A seed that fails replays the same run.
static class SimulationChecks
{
    static readonly TimeSpan Tick = TimeSpan.FromTicks(1);
    static readonly byte[] Get = "GET / HTTP/1.1\r\nHost: x\r\n\r\n"u8.ToArray();
    static readonly byte[] PostHead = "POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 10\r\n\r\n"u8.ToArray();
    static readonly byte[] Post = [.. PostHead, .. "0123456789"u8];

    sealed class Run
    {
        internal readonly ManualClock Clock = new();
        internal readonly ScriptedStream Peer = new();
        internal readonly ServerOptions Options;
        internal readonly Task Serving;
        internal int Handled;

        internal Run(Func<HttpResponse>? reply = null, ServerOptions? options = null, bool streaming = false,
            StreamingRequestHandler? reader = null)
        {
            Options = (options ?? new ServerOptions()) with { TimeProvider = Clock };
            // The streaming handler reads the upload itself, a piece at a time.
            Serving = reader != null ? HttpServer.ServeConnectionAsync(Peer, Options, reader) :
                streaming ? HttpServer.ServeConnectionAsync(Peer, Options, async (_, body, _) =>
            {
                byte[] piece = new byte[4096];
                while (await body.ReadAsync(piece) != 0) { }
                Interlocked.Increment(ref Handled);
                return new HttpResponse(204);
            }) : HttpServer.ServeConnectionAsync(Peer, Options, (_, _) =>
            {
                Interlocked.Increment(ref Handled);
                return ValueTask.FromResult(reply?.Invoke() ?? new HttpResponse(204));
            });
        }

        // Feed bytes and wait until the server has taken all of them, so the
        // time that follows is counted after they arrived.
        internal void Deliver(ReadOnlySpan<byte> bytes, string what)
        {
            Peer.Feed(bytes);
            Expect(() => Peer.Waiting || Serving.IsCompleted, $"{what}: the server did not take the bytes");
        }

        // One tick before the limit the connection is open. At the limit it
        // is closed and the handler has not finished.
        internal void ExpectCutAt(TimeSpan limit, string what)
        {
            Clock.Advance(limit - Clock.Elapsed - Tick);
            ExpectOpen(what);
            Clock.Advance(Tick);
            ExpectClosedUnhandled(what);
        }

        internal string Text => System.Text.Encoding.ASCII.GetString(Peer.Written);

        internal bool Replied => Peer.Written.AsSpan().StartsWith("HTTP/1.1 204"u8);

        // The server may finish a step on another thread. Real time bounds
        // only how long we look, never what the server sees.
        internal void Expect(Func<bool> done, string what)
        {
            // Shorter than every default deadline, so a server that is still
            // on the system clock cannot pass by waiting it out.
            if (!SpinWait.SpinUntil(done, TimeSpan.FromSeconds(3)))
                throw new InvalidDataException($"{what}, at {Clock.Elapsed}, wrote {Peer.Written.Length} bytes");
        }

        internal void ExpectOpen(string what)
        {
            if (Serving.IsCompleted) throw new InvalidDataException($"{what}: closed early at {Clock.Elapsed}");
        }

        internal void ExpectClosedUnhandled(string what)
        {
            Expect(() => Serving.IsCompleted, what + ": still open");
            if (Handled != 0 || Replied) throw new InvalidDataException($"{what}: the handler ran");
        }
    }

    // RFC 9112 §9.5 leaves the limit to us. One deadline covers the whole
    // head, wherever the client stops (CVE-2018-12122).
    static int StalledHeads()
    {
        for (int cut = 0; cut < Get.Length; cut++)
        {
            var run = new Run();
            run.Peer.Feed(Get.AsSpan(0, cut));
            run.Clock.Advance(run.Options.HeaderTimeout - Tick);
            run.ExpectOpen($"head cut at {cut}");
            run.Clock.Advance(Tick);
            run.ExpectClosedUnhandled($"head cut at {cut}");
        }
        return Get.Length;
    }

    // A client that got its reply and then says nothing holds the connection
    // only until the next head deadline (CVE-2019-5739).
    static void IdleAfterReply()
    {
        var run = new Run();
        run.Peer.Feed(Get);
        run.Expect(() => run.Replied, "no reply");
        run.Clock.Advance(run.Options.HeaderTimeout - Tick);
        run.ExpectOpen("idle after a reply");
        run.Clock.Advance(Tick);
        run.Expect(() => run.Serving.IsCompleted, "idle after a reply: still open");
        if (run.Handled != 1) throw new InvalidDataException("idle after a reply: the handler ran again");
    }

    // Progress must not renew the deadline.
    static void Drip()
    {
        var run = new Run();
        int seconds = (int)run.Options.HeaderTimeout.TotalSeconds;
        if (Get.Length <= seconds) throw new InvalidDataException("request too short to outlast the deadline");
        for (int i = 0; i < seconds; i++)
        {
            run.ExpectOpen($"drip byte {i}");
            run.Peer.Feed(Get.AsSpan(i, 1));
            run.Clock.Advance(TimeSpan.FromSeconds(1) - (i == seconds - 1 ? Tick : TimeSpan.Zero));
        }
        run.ExpectOpen("drip, one tick before the deadline");
        run.Clock.Advance(Tick);
        run.ExpectClosedUnhandled("drip");
    }

    static int StalledBodies()
    {
        for (int cut = PostHead.Length; cut < Post.Length; cut++)
        {
            var run = new Run();
            run.Peer.Feed(Post.AsSpan(0, cut));
            run.Clock.Advance(run.Options.BodyTimeout - Tick);
            run.ExpectOpen($"body cut at {cut}");
            run.Clock.Advance(Tick);
            run.ExpectClosedUnhandled($"body cut at {cut}");
        }
        return Post.Length - PostHead.Length;
    }

    // A timer can fire late. The rest of a body that arrives at its deadline,
    // before the timer has run, must still be refused. One tick earlier it
    // is served. See spec/TEARDOWN.md and lean/PhaseClock.lean.
    static void LateTimer()
    {
        foreach (bool atLimit in new[] { false, true })
        {
            var run = new Run();
            run.Peer.Feed(Post.AsSpan(0, PostHead.Length + 5));
            run.Clock.HoldTimers = true;
            run.Clock.Advance(run.Options.BodyTimeout - (atLimit ? TimeSpan.Zero : Tick));
            run.Peer.Feed(Post.AsSpan(PostHead.Length + 5));
            if (atLimit)
            {
                run.Expect(() => run.Serving.IsCompleted || run.Handled != 0, "late timer: still open at the body deadline");
                if (run.Handled != 0 || run.Replied) throw new InvalidDataException("late timer: a body that arrived at its deadline was served");
            }
            else
            {
                run.Expect(() => run.Replied, "late timer: a body one tick inside its deadline was not served");
            }
        }
    }

    // The same rule for a handler that reads the body itself. Bytes that arrive
    // at the deadline must not reach it, even though the timer has not run and
    // the reply would be lost anyway. Fault injection found this untested (#89).
    static void LateStreamedBytes()
    {
        foreach (bool atLimit in new[] { false, true })
        {
            int reads = 0, bytes = 0;
            var run = new Run(reader: async (_, body, _) =>
            {
                byte[] piece = new byte[64];
                for (int n; (n = await body.ReadAsync(piece)) != 0; Interlocked.Increment(ref reads))
                    if (Interlocked.Add(ref bytes, n) > 10)
                        throw new InvalidDataException("late streamed bytes: read past the end of the upload");
                return new HttpResponse(204);
            });
            run.Peer.Feed(Post.AsSpan(0, PostHead.Length + 5));
            run.Expect(() => Volatile.Read(ref reads) == 1 && run.Peer.Waiting, "late streamed bytes: the first five were not read");
            run.Clock.HoldTimers = true;
            run.Clock.Advance(run.Options.BodyTimeout - (atLimit ? TimeSpan.Zero : Tick));
            run.Peer.Feed(Post.AsSpan(PostHead.Length + 5));
            run.Expect(() => run.Serving.IsCompleted || run.Replied, "late streamed bytes: no end");
            if (atLimit ? Volatile.Read(ref bytes) != 5 || run.Replied : Volatile.Read(ref bytes) != 10 || !run.Replied)
                throw new InvalidDataException($"late streamed bytes: the handler read {bytes} bytes, {(atLimit ? "at" : "one tick before")} the deadline");
        }
    }

    // #101. Content bytes that earn a request body one more second.
    const int Rate = 64 * 1024;
    static readonly byte[] Content = new byte[3 * Rate + 5];

    static byte[] Head(long length) =>
        System.Text.Encoding.ASCII.GetBytes($"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: {length}\r\n\r\n");

    // The body deadline is the body timeout plus one second for every 64 KiB
    // of content received. One byte short of a step earns nothing. The same
    // bytes earn the same in one piece or in many, fixed or chunked, buffered
    // or read by a streaming handler whose own deadline is later.
    static int EarnedUploads()
    {
        int cases = 0;
        var patient = new ServerOptions { HandlerTimeout = TimeSpan.FromMinutes(10) };
        foreach (int received in new[] { 1, Rate - 1, Rate, 2 * Rate - 1, 2 * Rate, 3 * Rate + 5 })
        foreach (int piece in new[] { received, 1000 })
        foreach (bool chunked in new[] { false, true })
        foreach (bool streaming in new[] { false, true })
        {
            string what = $"upload of {received} bytes{(chunked ? " in chunks" : "")}{(streaming ? ", streamed" : "")}, pieces of {piece}";
            var run = new Run(options: patient, streaming: streaming);
            run.Peer.Feed(chunked ? "POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n"u8 : Head(received + 10));
            for (int sent = 0; sent < received; sent += piece)
            {
                int size = Math.Min(piece, received - sent);
                if (chunked) run.Peer.Feed(System.Text.Encoding.ASCII.GetBytes($"{size:x}\r\n"));
                run.Peer.Feed(Content.AsSpan(0, size));
                if (chunked) run.Peer.Feed("\r\n"u8);
            }
            run.Expect(() => run.Peer.Waiting, $"{what}: the server did not take the bytes");
            run.ExpectCutAt(run.Options.BodyTimeout + TimeSpan.FromSeconds(received / Rate), what);
            cases++;
        }
        return cases;
    }

    // Chunk framing earns nothing: 20,000 one-byte chunks are 120,000 bytes
    // on the wire and 20,000 bytes of content.
    static void ChunkFraming()
    {
        var run = new Run();
        run.Peer.Feed("POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n"u8);
        var wire = new byte[20000 * 6];
        for (int i = 0; i < wire.Length; i += 6) "1\r\na\r\n"u8.CopyTo(wire.AsSpan(i));
        run.Deliver(wire, "chunk framing");
        run.ExpectCutAt(run.Options.BodyTimeout, "upload of chunk framing");
    }

    // A declared length earns nothing. Only bytes that arrived do.
    static void DeclaredLength()
    {
        var run = new Run();
        run.Peer.Feed(Head(run.Options.MaxBodyBytes));
        run.Deliver(Content.AsSpan(0, 10), "declared length");
        run.ExpectCutAt(run.Options.BodyTimeout, "upload with a large declared length");
    }

    // One byte a second gains nothing (CVE-2018-12122 for a body).
    static void Trickle()
    {
        var run = new Run();
        int seconds = (int)run.Options.BodyTimeout.TotalSeconds;
        run.Peer.Feed(Head(1000));
        for (int i = 0; i < seconds; i++)
        {
            run.ExpectOpen($"trickled upload, byte {i}");
            run.Deliver(Content.AsSpan(0, 1), "trickled upload");
            if (i < seconds - 1) run.Clock.Advance(TimeSpan.FromSeconds(1));
        }
        run.ExpectCutAt(run.Options.BodyTimeout, "trickled upload");
    }

    // 64 KiB a second always finishes, however long the body takes. Half
    // that rate is cut off at exactly twice the body timeout: each piece
    // buys one second and uses two.
    static void SteadyUploads()
    {
        var run = new Run();
        int pieces = (int)run.Options.BodyTimeout.TotalSeconds + 10;
        run.Peer.Feed(Head((long)pieces * Rate));
        for (int i = 0; i < pieces; i++)
        {
            run.ExpectOpen($"steady upload, second {i}");
            run.Deliver(Content.AsSpan(0, Rate), "steady upload");
            if (i < pieces - 1) run.Clock.Advance(TimeSpan.FromSeconds(1));
        }
        if (run.Clock.Elapsed <= run.Options.BodyTimeout) throw new InvalidDataException("steady upload: too short to outlast the body timeout");
        run.Expect(() => run.Replied, "steady upload: a body sent at 64 KiB a second was not served");

        var slow = new Run();
        TimeSpan cut = 2 * slow.Options.BodyTimeout;
        slow.Peer.Feed(Head(slow.Options.MaxBodyBytes));
        for (TimeSpan at = TimeSpan.Zero; at < cut; at += TimeSpan.FromSeconds(2))
        {
            slow.Clock.Advance(at - slow.Clock.Elapsed);
            slow.ExpectOpen($"half-rate upload at {at}");
            slow.Deliver(Content.AsSpan(0, Rate), "half-rate upload");
        }
        slow.ExpectCutAt(cut, "half-rate upload");
    }

    // A timer can fire late. The clock decides at the moved deadline too:
    // the rest of a body that arrives exactly there is refused, and bytes
    // that arrive at the first deadline earn nothing.
    static void LateEarnedBytes()
    {
        foreach (bool atLimit in new[] { false, true })
        {
            var run = new Run();
            run.Peer.Feed(Head(Rate + 10));
            run.Deliver(Content.AsSpan(0, Rate), "late timer");
            run.Clock.HoldTimers = true;
            run.Clock.Advance(run.Options.BodyTimeout + TimeSpan.FromSeconds(1) - (atLimit ? TimeSpan.Zero : Tick));
            run.Peer.Feed(Content.AsSpan(0, 10));
            if (atLimit)
            {
                run.Expect(() => run.Serving.IsCompleted || run.Handled != 0, "late timer: still open at the moved body deadline");
                if (run.Handled != 0 || run.Replied) throw new InvalidDataException("late timer: a body that arrived at its moved deadline was served");
            }
            else run.Expect(() => run.Replied, "late timer: a body one tick inside its moved deadline was not served");

            var late = new Run();
            late.Peer.Feed(Head(2 * Rate));
            late.Deliver(Content.AsSpan(0, 10), "late bytes");
            late.Clock.HoldTimers = true;
            late.Clock.Advance(late.Options.BodyTimeout - (atLimit ? TimeSpan.Zero : Tick));
            late.Deliver(Content.AsSpan(0, Rate), "late bytes");
            if (atLimit) late.ExpectClosedUnhandled("upload whose 64 KiB arrived at the deadline");
            else
            {
                // In time by one tick, so the deadline moved by one second.
                late.ExpectOpen("upload whose 64 KiB arrived one tick before the deadline");
                late.Clock.Advance(TimeSpan.FromSeconds(1) + Tick);
                late.Peer.Feed(Content.AsSpan(0, Rate - 10));
                late.Expect(() => late.Serving.IsCompleted || late.Handled != 0, "late bytes: still open at the moved body deadline");
                if (late.Handled != 0 || late.Replied) throw new InvalidDataException("late bytes: a body that arrived at its moved deadline was served");
            }
        }
    }

    // A streaming handler shares the shorter of its own deadline and the
    // body deadline. Only the body deadline moves, so the handler deadline
    // cuts off an upload that has earned more than the handler has left.
    static void StreamedUploads()
    {
        foreach (var (handler, expected, outcome) in new[]
        {
            (TimeSpan.FromSeconds(30), TimeSpan.FromSeconds(30), ExchangeOutcome.HandlerTimeout),
            (TimeSpan.FromSeconds(30.5), TimeSpan.FromSeconds(30.5), ExchangeOutcome.HandlerTimeout),
            (TimeSpan.FromSeconds(31), TimeSpan.FromSeconds(31), ExchangeOutcome.BodyTimeout),
            (TimeSpan.FromSeconds(40), TimeSpan.FromSeconds(31), ExchangeOutcome.BodyTimeout),
        })
        {
            var metrics = new ServerMetrics();
            var run = new Run(options: new ServerOptions { HandlerTimeout = handler, Metrics = metrics }, streaming: true);
            string what = $"streamed upload with a {handler.TotalSeconds} s handler";
            run.Peer.Feed(Head(2 * Rate));
            run.Deliver(Content.AsSpan(0, Rate), what);
            run.ExpectCutAt(expected, what);
            if (metrics[outcome] != 1) throw new InvalidDataException($"{what}: not counted as {outcome}");
        }
    }

    // A duplex reply keeps the deadline the upload had when it started. The
    // handler reads 64 KiB, which earns one second, then hands the rest to
    // the reply. Another 128 KiB earns nothing, so both directions stop at
    // 31 s and the client never sees a terminal chunk.
    static void DuplexUploads()
    {
        var patient = new ServerOptions { HandlerTimeout = TimeSpan.FromMinutes(10), WriteTimeout = TimeSpan.FromMinutes(10) };
        foreach (bool more in new[] { false, true })
        {
            string what = $"duplex upload with {(more ? "128 KiB" : "nothing")} more";
            var metrics = new ServerMetrics();
            bool started = false, finished = false;
            var run = new Run(options: patient with { Metrics = metrics }, reader: async (_, body, _) =>
            {
                byte[] piece = new byte[4096];
                for (int left = Rate; left > 0;) left -= await body.ReadAsync(piece.AsMemory(0, Math.Min(left, piece.Length)));
                return HttpResponse.Duplex(async (input, output, _) =>
                {
                    Volatile.Write(ref started, true);
                    while (await input.ReadAsync(piece) != 0) { }
                    Volatile.Write(ref finished, true);
                });
            });
            run.Peer.Feed(Head(4 * Rate));
            run.Deliver(Content.AsSpan(0, Rate), what);
            run.Expect(() => Volatile.Read(ref started) && run.Peer.Waiting, $"{what}: no duplex reply");
            if (more) run.Deliver(Content.AsSpan(0, 2 * Rate), what);
            run.ExpectCutAt(run.Options.BodyTimeout + TimeSpan.FromSeconds(1), what);
            if (finished || run.Text.EndsWith("0\r\n\r\n")) throw new InvalidDataException($"{what}: finished an incomplete exchange");
            if (metrics[ExchangeOutcome.BodyTimeout] != 1) throw new InvalidDataException($"{what}: not counted as a body timeout");
        }
    }

    // RFC 9110 §15.2. An HTTP/1.1 client gets 100 Continue and Early Hints
    // before the final reply. An HTTP/1.0 client cannot read an interim
    // reply, so it gets neither, and its connection closes after one reply.
    static void InterimReplies()
    {
        foreach (string version in new[] { "1.1", "1.0" })
        {
            bool legacy = version == "1.0";
            var hinted = new Run(() => HttpResponse.EarlyHints("</style.css>; rel=preload",
                _ => ValueTask.FromResult(new HttpResponse(204))));
            hinted.Peer.Feed(System.Text.Encoding.ASCII.GetBytes($"GET / HTTP/{version}\r\nHost: x\r\n\r\n"));
            hinted.Expect(() => hinted.Text.Contains("HTTP/1.1 204"), $"hints for {version}: no final reply");
            bool sent = hinted.Text.StartsWith("HTTP/1.1 103 Early Hints\r\nLink: </style.css>; rel=preload\r\n\r\nHTTP/1.1 204");
            if (legacy ? hinted.Text.Contains(" 103 ") || !hinted.Text.StartsWith("HTTP/1.1 204") : !sent)
                throw new InvalidDataException($"hints for HTTP/{version}: wrote {hinted.Text.Split("\r\n")[0]}");

            var expecting = new Run();
            expecting.Peer.Feed(System.Text.Encoding.ASCII.GetBytes(
                $"POST / HTTP/{version}\r\nHost: x\r\nExpect: 100-continue\r\nContent-Length: 5\r\n\r\n"));
            if (legacy)
            {
                if (expecting.Peer.Written.Length != 0) throw new InvalidDataException("100 Continue was sent to HTTP/1.0");
            }
            else expecting.Expect(() => expecting.Text == "HTTP/1.1 100 Continue\r\n\r\n", "no 100 Continue for HTTP/1.1");
            expecting.Peer.Feed("01234"u8);
            expecting.Expect(() => expecting.Text.Contains("HTTP/1.1 204"), $"expect for {version}: no final reply");
            if (legacy)
            {
                if (expecting.Text.Contains(" 100 ")) throw new InvalidDataException("100 Continue was sent to HTTP/1.0");
                if (!expecting.Text.Contains("Connection: close")) throw new InvalidDataException("the reply to HTTP/1.0 does not announce the close");
                expecting.Expect(() => expecting.Serving.IsCompleted, "the HTTP/1.0 connection stayed open");
                hinted.Expect(() => hinted.Serving.IsCompleted, "the hinted HTTP/1.0 connection stayed open");
            }
            else if (expecting.Serving.IsCompleted) throw new InvalidDataException("the HTTP/1.1 connection closed after one reply");
        }
    }

    // Split one request at random places with random pauses. An independent
    // rule says whether it must be served: the head must be complete before
    // its deadline and the body before its own, counted from the head.
    static (int served, int refused) Seeds(int count)
    {
        int served = 0, refused = 0;
        for (int seed = 0; seed < count; seed++)
        {
            var random = new Random(seed);
            byte[] wire = random.Next(2) == 0 ? Get : Post;
            int headLength = wire == Get ? Get.Length : PostHead.Length;
            var run = new Run();
            long head = run.Options.HeaderTimeout.Ticks, body = run.Options.BodyTimeout.Ticks;
            long now = 0, headDone = -1;
            bool expected = true;
            int sent = 0;
            while (sent < wire.Length && expected)
            {
                // Mostly short pauses, sometimes one near or past a deadline.
                long pause = random.Next(6) switch
                {
                    0 => 0,
                    1 => random.NextInt64(head - 2, head + 3),
                    2 => random.NextInt64(body - 2, body + 3),
                    _ => random.NextInt64(TimeSpan.FromSeconds(4).Ticks),
                };
                long limit = headDone < 0 ? head : headDone + body;
                if (now + pause >= limit)
                {
                    expected = false;
                    run.Clock.Advance(TimeSpan.FromTicks(limit - now - 1));
                    run.ExpectOpen($"seed {seed}, one tick before the deadline");
                    run.Clock.Advance(Tick);
                    break;
                }
                run.Clock.Advance(TimeSpan.FromTicks(pause));
                now += pause;
                int size = random.Next(1, wire.Length - sent + 1);
                run.Peer.Feed(wire.AsSpan(sent, size));
                sent += size;
                if (headDone < 0 && sent >= headLength) headDone = now;
            }
            if (expected)
            {
                run.Expect(() => run.Replied, $"seed {seed}: no reply");
                if (run.Handled != 1) throw new InvalidDataException($"seed {seed}: handler ran {run.Handled} times");
                run.Peer.End();
                run.Expect(() => run.Serving.IsCompleted, $"seed {seed}: open after the client left");
                served++;
            }
            else
            {
                run.ExpectClosedUnhandled($"seed {seed}");
                refused++;
            }
        }
        return (served, refused);
    }

    public static void Check(int seeds)
    {
        long start = Stopwatch.GetTimestamp();
        int heads = StalledHeads();
        IdleAfterReply();
        Drip();
        int bodies = StalledBodies();
        Trickle();
        LateTimer();
        LateStreamedBytes();
        DeclaredLength();
        ChunkFraming();
        int earned = EarnedUploads();
        SteadyUploads();
        LateEarnedBytes();
        StreamedUploads();
        DuplexUploads();
        InterimReplies();
        var (served, refused) = Seeds(seeds);
        Console.WriteLine($"Simulated {heads} stalled heads, {bodies} stalled bodies, {earned} uploads cut off at the deadline they earned, " +
            "a trickled, a steady and a half-rate upload, a duplex upload that earns no more, an idle client, a late timer, interim replies, one byte a second, and " + $"{seeds} seeded " +
            $"schedules ({served} served, {refused} cut off at the tick) in {Stopwatch.GetElapsedTime(start).TotalSeconds:F1} s with no socket");
    }
}
