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

        internal Run(Func<HttpResponse>? reply = null)
        {
            Options = new ServerOptions { TimeProvider = Clock };
            Serving = HttpServer.ServeConnectionAsync(Peer, Options, (_, _) =>
            {
                Interlocked.Increment(ref Handled);
                return ValueTask.FromResult(reply?.Invoke() ?? new HttpResponse(204));
            });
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
        LateTimer();
        InterimReplies();
        var (served, refused) = Seeds(seeds);
        Console.WriteLine($"Simulated {heads} stalled heads, {bodies} stalled bodies, an idle client, a late timer, interim replies, one byte a second, and {seeds} seeded " +
            $"schedules ({served} served, {refused} cut off at the tick) in {Stopwatch.GetElapsedTime(start).TotalSeconds:F1} s with no socket");
    }
}
