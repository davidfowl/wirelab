using System.Text;
using Http11;
using Simulation;

static class ListenerSchedules
{
    sealed class Coverage
    {
        internal int Accepted, Reused, Retired, Drained, Forced, Borrowed, Retried;
    }

    static void Run(int seed, Coverage counts)
    {
        var random = new Random(seed);
        var clock = new ManualClock { HoldTimers = false };
        var context = new ScheduleContext();
        using var stop = new CancellationTokenSource();
        int slots = random.Next(2, 6);
        bool borrowed = random.Next(2) == 0, timeout = random.Next(2) == 0;
        bool retry = borrowed && random.Next(2) == 0;
        var budget = new RequestBodyBudget(2);
        Exception? error = null;
        var options = new ServerOptions
        {
            MaxConnections = slots, MaxBodyBytes = 2, BodyBudget = budget, TimeProvider = clock,
            ShutdownTimeout = TimeSpan.FromMilliseconds(500), ConnectionError = ex => error = ex
        };
        var paths = new List<string>();
        ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            paths.Add(request.Path);
            return ValueTask.FromResult(new HttpResponse(200, Encoding.ASCII.GetBytes(request.Path)));
        }

        void Require(bool ok, string rule)
        {
            if (!ok || error != null)
                throw new InvalidDataException($"listener seed {seed}, {clock.Elapsed}, {slots} slots: {rule}", error);
        }
        void Step(Action act)
        {
            var saved = SynchronizationContext.Current;
            SynchronizationContext.SetSynchronizationContext(context);
            try
            {
                act();
                context.Drain(random);
            }
            finally { SynchronizationContext.SetSynchronizationContext(saved); }
        }
        void Advance(TimeSpan by) => Step(() => clock.Advance(by));
        static string Text(ScriptedSocket socket) => Encoding.ASCII.GetString(socket.Stream.Written);

        var server = new ScriptedSocket { FailNextAccept = retry };
        Task<ShutdownResult> result = null!;
        Step(() =>
        {
            if (borrowed)
                result = HttpServer.ListenGracefullyAsync(server, options, Handle, stop.Token);
            else
            {
                result = HttpServer.ListenGracefullyAsync(options, Handle, stop.Token);
                server = ScriptedListener.Bound!;
            }
        });
        Require(server.Attempts == slots, "wrong accept capacity");
        if (retry)
        {
            Advance(options.AcceptRetryDelay - TimeSpan.FromTicks(1));
            Require(server.Attempts == slots, "accept retry too soon");
            Advance(TimeSpan.FromTicks(1));
            Require(server.Attempts == slots + 1, "accept did not recover");
            counts.Retried++;
        }

        // One old idle peer, one admitted upload and optionally partial heads.
        // No queue pressure yet, even after a complete watcher interval.
        ScriptedSocket Connect()
        {
            var peer = server.Connect();
            Step(() => { }); // Deliver the accept before advancing the clock.
            return peer;
        }
        var oldest = Connect();
        if (random.Next(2) == 0)
        {
            Step(() => oldest.Stream.Feed("GET /warm HTTP/1.1\r\nHost: a\r\n\r\n"u8));
            Require(Text(oldest).EndsWith("\r\n\r\n/warm"), "missing warm reply");
            counts.Reused++;
        }
        Advance(TimeSpan.FromMilliseconds(random.Next(1, 80)));
        var others = new List<ScriptedSocket>();
        int posting = random.Next(slots - 1);
        for (int i = 0; i < slots - 1; i++)
        {
            var peer = Connect();
            others.Add(peer);
            if (i == posting)
                Step(() => peer.Stream.Feed("POST /post HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\nContent-Length: 2\r\n\r\na"u8));
            else if (random.Next(2) == 0) Step(() => peer.Stream.Feed("GET /unfinished HTTP/1.1\r\n"u8));
        }
        var upload = others[posting];
        const string grant = "HTTP/1.1 100 Continue\r\n\r\n";
        Require(server.Accepts == slots && Text(upload) == grant && budget.Available == 0, "upload not admitted");
        var interval = TimeSpan.FromMilliseconds(100);
        Advance(interval);
        Require(oldest.Disposals == 0 && oldest.Retirements == 0, "idle peer lost without a waiter");

        // A new peer waits until the next poll, then finishes while the POST
        // is still waiting for its second byte. The slot must be reusable.
        var waiting = server.Connect();
        waiting.Stream.WriteAbandoned = () => error = new IOException("waiting reply abandoned");
        waiting.Stream.Feed("GET /other HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8);
        waiting.Stream.End();
        int delay = random.Next(1, 100);
        Advance(TimeSpan.FromMilliseconds(delay));
        Require(server.Queued == 1 && server.Accepts == slots, "slot limit exceeded");
        Advance(TimeSpan.FromMilliseconds(100 - delay));
        Require(oldest.Retirements == 1 && oldest.Disposals == 1, "idle watcher missed the waiting client");
        Require(server.Accepts == slots + 1 && waiting.Disposals == 1 && waiting.Fin == 1 &&
            Text(waiting).EndsWith("\r\n\r\n/other"), "waiting client did not finish");
        Require(others.All(p => p.Disposals == 0 && p.Retirements == 0), "busy peer retired");
        counts.Retired++;

        // Stop with a pending accept. An inherited backlog belongs to the
        // next generation. An admitted upload still owns its reservation.
        Step(stop.Cancel);
        if (borrowed)
        {
            server.Connect();
            counts.Borrowed++;
        }
        Advance(options.ShutdownTimeout - TimeSpan.FromTicks(1));
        Require(!result.IsCompleted && budget.Available == 0 && upload.Disposals == 0,
            "shutdown dropped an admitted upload");
        if (timeout)
        {
            Advance(TimeSpan.FromTicks(1));
            Require(result.IsCompletedSuccessfully && result.Result == ShutdownResult.TimedOut &&
                Text(upload) == grant && !paths.Contains("/post"), "shutdown deadline missed");
            counts.Forced++;
        }
        else
        {
            Step(() =>
            {
                upload.Stream.Feed("bGET /later HTTP/1.1\r\nHost: a\r\n\r\n"u8);
                upload.Stream.End();
            });
            Require(result.IsCompletedSuccessfully && result.Result == ShutdownResult.Drained &&
                Text(upload).StartsWith(grant + "HTTP/1.1 200 OK") && Text(upload).EndsWith("\r\n\r\n/post") &&
                Text(upload).Contains("Connection: close\r\n") && upload.Fin == 1, "admitted upload did not drain");
            counts.Drained++;
        }
        Require(server.Disposals == (borrowed ? 0 : 1) && server.Queued == (borrowed ? 1 : 0),
            "listener ownership lost");
        Require(server.Accepts == slots + 1 && others.All(p => p.Disposals == 1) &&
            budget.Available == budget.Capacity, "lost slot or body reservation");
        Require(paths.Count == (oldest.Stream.Written.Length == 0 ? 0 : 1) + (timeout ? 1 : 2) &&
            paths.Count(p => p == "/other") == 1, "wrong dispatch count");
        counts.Accepted += server.Accepts;
    }

    // #121. Queue G in the receive buffer, then delay delivery across a poll.
    // With a second idle peer the waiter should get its slot at that poll.
    // Otherwise the waiter needs a fresh idle interval after the second GET.
    static void Readable(bool spare)
    {
        var clock = new ManualClock { HoldTimers = false };
        var context = new ScheduleContext();
        var random = new Random(121);
        using var stop = new CancellationTokenSource();
        var listener = new ScriptedSocket();
        var options = new ServerOptions { MaxConnections = spare ? 2 : 1, TimeProvider = clock };
        var paths = new List<string>();
        ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            paths.Add(request.Path);
            return ValueTask.FromResult(HttpResponse.Text(request.Path));
        }
        void Step(Action act)
        {
            var saved = SynchronizationContext.Current;
            SynchronizationContext.SetSynchronizationContext(context);
            try { act(); context.Drain(random); }
            finally { SynchronizationContext.SetSynchronizationContext(saved); }
        }
        void Advance(int ms) => Step(() => clock.Advance(TimeSpan.FromMilliseconds(ms)));

        Task<ShutdownResult> result = null!;
        Step(() => result = HttpServer.ListenGracefullyAsync(listener, options, Handle, stop.Token));
        var peer = listener.Connect();
        Step(() => peer.Stream.Feed("GET /warm HTTP/1.1\r\nHost: a\r\n\r\n"u8));
        if (peer.ReadAttempts != 2 || !peer.Stream.Written.AsSpan().EndsWith("\r\n\r\n/warm"u8))
            throw new InvalidDataException("missing pending read after warm reply");
        ScriptedSocket? younger = null;
        if (spare)
        {
            Advance(1); // Distinct stamps so the readable peer is first.
            Step(() => younger = listener.Connect());
        }
        var waiting = listener.Connect();
        waiting.Stream.Feed("GET /waiting HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8);
        waiting.Stream.End();
        Advance(99);
        peer.QueueInput("G"u8);
        Advance(1);
        if (peer.Available != 1 || peer.WorkerChecks != 0 || peer.Retirements != 0 || peer.Disposals != 0)
            throw new InvalidDataException("retired peer with readable input");
        if (younger != null && (younger.Retirements != 1 || younger.Disposals != 1 || waiting.Disposals != 1))
            throw new InvalidDataException("readable candidate blocked idle peer");
        Step(peer.DeliverInput);
        Advance(100);
        int queued = spare ? 0 : 1;
        if (peer.Available != 0 || peer.ReadAttempts != 3 || peer.Retirements != 0 || listener.Queued != queued)
            throw new InvalidDataException("lost partial request after delivery");
        Step(() => peer.Stream.Feed("ET /next HTTP/1.1\r\nHost: a\r\n\r\n"u8));
        Advance(99);
        if (peer.Retirements != 0 || listener.Queued != queued || !peer.Stream.Written.AsSpan().EndsWith("\r\n\r\n/next"u8))
            throw new InvalidDataException("fresh idle interval lost");
        Advance(1);
        if (spare) Step(peer.Stream.End);
        string[] expected = spare ? ["/warm", "/waiting", "/next"] : ["/warm", "/next", "/waiting"];
        if (peer.Retirements != (spare ? 0 : 1) || peer.Disposals != 1 || waiting.Disposals != 1 ||
            !waiting.Stream.Written.AsSpan().EndsWith("\r\n\r\n/waiting"u8) ||
            !paths.SequenceEqual(expected))
            throw new InvalidDataException("waiting client did not progress after idle interval");
        Step(stop.Cancel);
        if (!result.IsCompletedSuccessfully || result.Result != ShutdownResult.Drained)
            throw new InvalidDataException("readable schedule did not drain");
    }

    enum Recovery { Whole, Split, Deadline, Stop }

    // #157. The watcher saw an empty socket. Hold the cancelled read until
    // input arrives, then delay delivery of the recovery read independently.
    static void CancelledRead(Recovery mode)
    {
        var clock = new ManualClock();
        var context = new ScheduleContext();
        var random = new Random(157);
        using var stop = new CancellationTokenSource();
        var listener = new ScriptedSocket();
        var peer = listener.Connect();
        var options = new ServerOptions
        {
            MaxConnections = 1, TimeProvider = clock, HeaderTimeout = TimeSpan.FromMilliseconds(250)
        };
        var paths = new List<string>();
        ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            paths.Add(request.Path);
            return ValueTask.FromResult(HttpResponse.Text(request.Path));
        }
        void Step(Action act)
        {
            var saved = SynchronizationContext.Current;
            SynchronizationContext.SetSynchronizationContext(context);
            try { act(); context.Drain(random); }
            finally { SynchronizationContext.SetSynchronizationContext(saved); }
        }
        void Advance(int ms) => Step(() => clock.Advance(TimeSpan.FromMilliseconds(ms)));

        Task<ShutdownResult> result = null!;
        Step(() => result = HttpServer.ListenGracefullyAsync(listener, options, Handle, stop.Token));
        peer.HeldRead = new();
        Step(() => peer.Stream.Feed("GET /warm HTTP/1.1\r\nHost: a\r\n\r\n"u8));
        var waiting = listener.Connect();
        waiting.Stream.Feed("GET /waiting HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8);
        waiting.Stream.End();
        Advance(100);
        if (!peer.HeldToken.IsCancellationRequested || peer.AvailabilityChecks != 1 ||
            peer.WorkerChecks != 0 || !peer.Stream.Written.AsSpan().EndsWith("\r\n\r\n/warm"u8))
            throw new InvalidDataException("expected an idle cancellation after the first reply");

        peer.QueueInput(mode == Recovery.Whole ? "GET /next HTTP/1.1\r\nHost: a\r\n\r\n"u8 : "G"u8);
        Step(() => peer.HeldRead.SetCanceled(peer.HeldToken));
        if (peer.WorkerChecks != 1 || peer.ReadAttempts != 3 || peer.Retirements != 0 ||
            peer.Disposals != 0 || listener.Queued != 1)
            throw new InvalidDataException("lost queued bytes after idle cancellation");

        if (mode is Recovery.Deadline or Recovery.Stop)
        {
            Advance(149);
            if (peer.Disposals != 0 || peer.ReadAttempts != 3 || peer.WorkerChecks != 1)
                throw new InvalidDataException("recovery followed a fresh idle timer");
            if (mode == Recovery.Deadline) Advance(1);
            else Step(stop.Cancel);
            if (peer.Disposals != 1 || peer.Retirements != 0 ||
                (mode == Recovery.Stop ? listener.Queued != 1 : waiting.Disposals != 1))
                throw new InvalidDataException("recovery ignored the original deadline or shutdown");
        }
        else
        {
            Step(peer.DeliverInput);
            if (mode == Recovery.Split)
            {
                Advance(100);
                if (peer.Retirements != 0 || listener.Queued != 1)
                    throw new InvalidDataException("retired a recovered partial request");
                Step(() => peer.Stream.Feed("ET /next HTTP/1.1\r\nHost: a\r\n\r\n"u8));
            }
            Advance(99);
            if (!peer.Stream.Written.AsSpan().EndsWith("\r\n\r\n/next"u8) || listener.Queued != 1)
                throw new InvalidDataException("missing recovered reply or new idle interval");
            Advance(1);
            if (peer.Retirements != 1 || peer.Disposals != 1 || peer.WorkerChecks != 2)
                throw new InvalidDataException("idle worker did not release after recovery");
        }
        if (mode != Recovery.Stop &&
            (!waiting.Stream.Written.AsSpan().EndsWith("\r\n\r\n/waiting"u8) || waiting.Disposals != 1))
            throw new InvalidDataException("waiter stranded after recovery");
        string[] expected = mode switch
        {
            Recovery.Stop => ["/warm"],
            Recovery.Deadline => ["/warm", "/waiting"],
            _ => ["/warm", "/next", "/waiting"]
        };
        Step(stop.Cancel);
        if (!result.IsCompletedSuccessfully || result.Result != ShutdownResult.Drained ||
            !paths.SequenceEqual(expected)) throw new InvalidDataException("incorrect dispatch after recovery");
    }

    // Reproduce the competing-key trace from AddressLimit.tla. The first
    // peer has not sent a head and the last peer belongs to another /64.
    static void Addresses()
    {
        var clock = new ManualClock { HoldTimers = false };
        var context = new ScheduleContext();
        var random = new Random(112);
        using var stop = new CancellationTokenSource();
        var listener = new ScriptedSocket();
        var options = new ServerOptions
        {
            MaxConnections = 4, MaxConnectionsPerAddress = 1, TimeProvider = clock
        };
        int calls = 0;
        ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            calls++;
            return ValueTask.FromResult(HttpResponse.Text("ok"));
        }
        void Step(Action act)
        {
            var saved = SynchronizationContext.Current;
            SynchronizationContext.SetSynchronizationContext(context);
            try { act(); context.Drain(random); }
            finally { SynchronizationContext.SetSynchronizationContext(saved); }
        }
        ScriptedSocket Connect(string address, bool refuse = false)
        {
            ScriptedSocket peer = null!;
            Step(() => peer = listener.Connect(address));
            if (refuse)
            {
                if (peer.Disposals != 1 || peer.ReadAttempts != 0 ||
                    !peer.Stream.Written.AsSpan().StartsWith("HTTP/1.1 503 "u8))
                    throw new InvalidDataException($"expected refusal before reading {address}");
            }
            else if (peer.Disposals != 0 || peer.ReadAttempts == 0)
                throw new InvalidDataException($"unexpected refusal of {address}");
            return peer;
        }

        Task<ShutdownResult> result = null!;
        Step(() => result = HttpServer.ListenGracefullyAsync(listener, options, Handle, stop.Token));
        var a = Connect("2001:db8:1:2::1");
        Connect("2001:db8:1:2:ffff::2", refuse: true);
        var b = Connect("2001:db8:1:3::1");
        var v4 = Connect("192.0.2.1");
        Connect("::ffff:192.0.2.1", refuse: true);
        Step(() => a.Stream.Feed("GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8));
        if (a.Fin != 1 || a.Disposals != 0) throw new InvalidDataException("missing drain window");
        Connect("2001:db8:1:2::3", refuse: true);
        Step(a.Stream.End);
        var replacement = Connect("2001:db8:1:2::3");
        Step(() => { replacement.Stream.End(); v4.Stream.End(); b.Stream.End(); });
        Step(stop.Cancel);
        if (!result.IsCompletedSuccessfully || result.Result != ShutdownResult.Drained ||
            a.Disposals != 1 || replacement.Disposals != 1 || calls != 1)
            throw new InvalidDataException("address ownership survived shutdown");
    }

    // Equal idle timestamps are ordered by slot. The scheduler chooses
    // which worker accepts first after the launch gate opens (#233).
    static void OrderBySlot(ScriptedSocket[] peers)
    {
        Array.Sort(peers, (a, b) => a.Slot.CompareTo(b.Slot));
        for (int i = 0; i < peers.Length; i++)
            if (peers[i].Slot != i) throw new InvalidDataException("missing or duplicate slot");
    }

    // #145. Give the first selected reads and the socket drains separate
    // gates. A second scan must not spend another batch on the same arrival.
    static void DelayedBatch(int slots, int batch, int readsWon)
    {
        var clock = new ManualClock();
        var context = new ScheduleContext();
        var random = new Random(145);
        using var stop = new CancellationTokenSource();
        var listener = new ScriptedSocket();
        var peers = Enumerable.Range(0, slots).Select(_ => listener.Connect()).ToArray();
        foreach (var peer in peers) peer.HoldFirstSlots = batch;
        var options = new ServerOptions
        {
            MaxConnections = slots, TimeProvider = clock, DrainTimeout = TimeSpan.FromSeconds(1)
        };
        void Step(Action act)
        {
            var saved = SynchronizationContext.Current;
            SynchronizationContext.SetSynchronizationContext(context);
            try { act(); context.Drain(random); }
            finally { SynchronizationContext.SetSynchronizationContext(saved); }
        }
        void Tick() => Step(() => clock.Advance(TimeSpan.FromMilliseconds(100)));
        int Retired() => peers.Sum(p => p.Retirements);

        Task<ShutdownResult> result = null!;
        Step(() => result = HttpServer.ListenGracefullyAsync(listener, options,
            (request, _) => ValueTask.FromResult(HttpResponse.Text(request.Path)), stop.Token));
        OrderBySlot(peers);
        var waiting = listener.Connect();
        waiting.Stream.Feed("GET /waiting HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8);
        waiting.Stream.End();
        Tick();
        if (listener.Queued != 1 || peers.Take(batch).Any(p => !p.HeldToken.IsCancellationRequested) ||
            Retired() != 0) throw new InvalidDataException("wrong initial selection");

        // Keep every cancellation unresolved for another scan, then let
        // the reads either return a byte or acknowledge cancellation.
        Tick();
        Step(() =>
        {
            for (int i = 0; i < batch; i++)
                if (i < readsWon) peers[i].HeldRead!.SetResult(1);
                else peers[i].HeldRead!.SetCanceled(peers[i].HeldToken);
        });
        int closing = batch - readsWon;
        if (Retired() != closing || listener.Queued != 1)
            throw new InvalidDataException($"repeated selection during reads: {Retired()} retired, expected {closing}");
        Tick();
        if (closing > 0)
        {
            if (Retired() != closing || listener.Queued != 1 || peers.Any(p => p.Disposals != 0))
                throw new InvalidDataException($"repeated selection during drain: {Retired()} retired, expected {closing}");
            Step(() => { foreach (var peer in peers.Skip(readsWon).Take(closing)) peer.Stream.End(); });
        }
        if (closing > 0 && Retired() != closing)
            throw new InvalidDataException($"repeated selection during release: {Retired()} retired, expected {closing}");
        // When every read won, the next idle peer must give up its slot.
        if (waiting.Disposals != 1 || !waiting.Stream.Written.AsSpan().EndsWith("\r\n\r\n/waiting"u8) ||
            listener.Accepts != slots + 1 || Retired() != Math.Max(1, closing))
            throw new InvalidDataException("waiting client stranded after selection");
        Step(() =>
        {
            foreach (var peer in peers.Take(readsWon))
                peer.Stream.Feed("ET /next HTTP/1.1\r\nHost: a\r\n\r\n"u8);
        });
        if (peers.Take(readsWon).Any(p => !p.Stream.Written.AsSpan().EndsWith("\r\n\r\n/next"u8)))
            throw new InvalidDataException("lost positive read during selection");
        Step(() => { foreach (var peer in peers) peer.Stream.End(); });
        Step(stop.Cancel);
        if (!result.IsCompletedSuccessfully || result.Result != ShutdownResult.Drained ||
            peers.Any(p => p.Disposals != 1)) throw new InvalidDataException("delayed batch failed to drain");
    }

    // #152. Hold queued GETs across watcher polls. With a prefilled backlog
    // each slot accepts synchronously in index order at the same clock stamp.
    static void ReadableSweep(int slots, int silent = 1, bool warmFirst = false)
    {
        const int probes = 32;
        var clock = new ManualClock();
        var context = new ScheduleContext();
        var random = new Random(152);
        using var stop = new CancellationTokenSource();
        var listener = new ScriptedSocket();
        var peers = Enumerable.Range(0, slots).Select(_ => listener.Connect()).ToArray();
        var options = new ServerOptions { MaxConnections = slots, TimeProvider = clock };
        void Step(Action act)
        {
            var saved = SynchronizationContext.Current;
            SynchronizationContext.SetSynchronizationContext(context);
            try { act(); context.Drain(random); }
            finally { SynchronizationContext.SetSynchronizationContext(saved); }
        }
        void Advance(int ms) => Step(() => clock.Advance(TimeSpan.FromMilliseconds(ms)));

        Task<ShutdownResult> result = null!;
        Step(() => result = HttpServer.ListenGracefullyAsync(listener, options,
            (request, _) => ValueTask.FromResult(HttpResponse.Text(request.Path)), stop.Token));
        OrderBySlot(peers);
        if (peers.Any(p => p.ReadAttempts != 1)) throw new InvalidDataException("missing pending reads");
        bool allReadable = silent == 0;
        var spare = warmFirst || allReadable ? peers[0] : peers[^silent];
        if (warmFirst)
        {
            // A lower slot index can have a later stamp. Let it qualify
            // before queueing the waiter so both batches are stable.
            Advance(1);
            Step(() => spare.Stream.Feed("GET /warm HTTP/1.1\r\nHost: a\r\n\r\n"u8));
            Advance(99);
        }
        var readable = warmFirst ? peers.Skip(1) : peers.Take(slots - silent);
        foreach (var peer in readable) peer.QueueInput("GET /held HTTP/1.1\r\nHost: a\r\n\r\n"u8);
        var waiting = listener.Connect();
        waiting.Stream.Feed("GET /waiting HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8);
        waiting.Stream.End();

        void Sweep(bool expectAdmission)
        {
            for (int offset = 0; offset < slots; offset += probes)
            {
                int before = peers.Sum(p => p.AvailabilityChecks);
                Advance(99);
                if (listener.Queued != 1 || peers.Any(p => p.Retirements != 0))
                    throw new InvalidDataException("early selection during readable sweep");
                Advance(1);
                if (peers.Sum(p => p.AvailabilityChecks) - before > probes)
                    throw new InvalidDataException("too many socket probes per poll");
                // In the all-readable case, let the first peer finish its
                // GET. Its next wait will be 100 ms old at the next poll,
                // but only the next sweep may count this newer stamp.
                if (!expectAdmission && offset == 0) Step(spare.DeliverInput);
            }
            if (expectAdmission && (listener.Accepts != slots + 1 || waiting.Disposals != 1 ||
                !waiting.Stream.Written.AsSpan().EndsWith("\r\n\r\n/waiting"u8) || spare.Retirements != 1))
                throw new InvalidDataException($"readable batch stranded waiter at {slots} slots");
            if (!expectAdmission && (listener.Queued != 1 || peers.Any(p => p.Retirements != 0)))
                throw new InvalidDataException("fresh wait entered an unfinished sweep");
            // With eight remaining silent peers only the first may be
            // claimed. A full second-page budget would retire all eight.
            if (silent > 1 && peers.Sum(p => p.Retirements) != 1)
                throw new InvalidDataException("too many retirements on the second page");
            int checkedPeers = slots - Math.Max(0, silent - 1);
            for (int i = 0; i < slots; i++)
                if (peers[i].AvailabilityChecks != (i < checkedPeers ? 1 : 0))
                    throw new InvalidDataException("skipped or repeated a peer during a sweep");
        }

        Sweep(!allReadable);
        if (allReadable)
        {
            if (!spare.Stream.Written.AsSpan().EndsWith("\r\n\r\n/held"u8))
                throw new InvalidDataException("delayed GET did not complete");
            foreach (var peer in peers) peer.AvailabilityChecks = 0;
            Sweep(true);
        }
        // The remaining silent peers can now send their first requests.
        if (silent > 1)
            foreach (var peer in peers.Skip(slots - silent + 1))
                peer.QueueInput("GET /held HTTP/1.1\r\nHost: a\r\n\r\n"u8);
        Step(() =>
        {
            foreach (var peer in peers.Where(p => p != spare))
            {
                peer.DeliverInput();
                peer.Stream.End();
            }
        });
        Step(stop.Cancel);
        if (!result.IsCompletedSuccessfully || result.Result != ShutdownResult.Drained ||
            peers.Any(p => p.Disposals != 1 || (p != spare &&
                (p.Retirements != 0 || !p.Stream.Written.AsSpan().EndsWith("\r\n\r\n/held"u8)))))
            throw new InvalidDataException("lost a readable peer during sweep");
    }

    static int Main(string[] args)
    {
        var totals = new Coverage();
        int count = int.Parse(args[0]);
        try
        {
            for (int seed = 0; seed < count; seed++) Run(seed, totals);
            Addresses();
            Readable(spare: false);
            Readable(spare: true);
            DelayedBatch(128, 16, 0);
            DelayedBatch(128, 16, 13); // TLC counterexample when drain forgets its selection.
            DelayedBatch(128, 16, 15);
            DelayedBatch(8, 1, 1);
            foreach (var mode in Enum.GetValues<Recovery>()) CancelledRead(mode);
            ReadableSweep(32);
            ReadableSweep(33);
            ReadableSweep(40, silent: 8);
            ReadableSweep(128);
            ReadableSweep(34, warmFirst: true);
            ReadableSweep(33, silent: 0);
            ReadableSweep(64, silent: 0);
            if (count >= 100 && (totals.Retired != count || totals.Drained == 0 || totals.Forced == 0 ||
                totals.Retried == 0 || totals.Reused == 0 || totals.Borrowed == count))
                throw new InvalidDataException("incomplete listener coverage");
        }
        catch (InvalidDataException e)
        {
            Console.Error.WriteLine(e);
            return 1;
        }
        Console.WriteLine($"{count} listener schedules, {totals.Accepted} accepted, {totals.Retried} retries, " +
            $"{totals.Retired} retired ({totals.Reused} after a reply), {totals.Borrowed} borrowed, " +
            $"{totals.Drained} drained, {totals.Forced} timed out");
        return 0;
    }
}
