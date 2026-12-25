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

    static int Main(string[] args)
    {
        var totals = new Coverage();
        int count = int.Parse(args[0]);
        try
        {
            for (int seed = 0; seed < count; seed++) Run(seed, totals);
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
