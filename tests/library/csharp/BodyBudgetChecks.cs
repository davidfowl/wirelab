#nullable enable
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

// Give several listeners and hosted connections one budget of four bytes.
// Three is the largest request, so a chunked upload reserves three.
static class BodyBudgetChecks
{
    const string Grant = "HTTP/1.1 100", Refusal = "HTTP/1.1 503", Reply = "HTTP/1.1 200";
    static readonly string Two = Head("Content-Length: 2"), Three = Head("Content-Length: 3"),
        Chunks = Head("Transfer-Encoding: chunked");

    static string Head(string framing) =>
        $"POST / HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\nConnection: close\r\n{framing}\r\n\r\n";

    static ValueTask<HttpResponse> Ok(HttpRequest request, CancellationToken token) => new(HttpResponse.Text("ok"));

    static ServerOptions Options(RequestBodyBudget? budget) => new()
    {
        MaxBodyBytes = 3, MaxBufferedBodyBytes = 4, BodyBudget = budget, ShutdownTimeout = TimeSpan.FromMilliseconds(150)
    };

    public static async Task Check()
    {
        Validation();
        await Between("listeners", new Listener(), new Listener());
        await Between("hosted connections", new Hosted(), new Hosted());
        await Between("a listener and a hosted connection", new Listener(), new Hosted());
        await Separate();
        await Stopped();
        await Streaming();
        await Load();
        foreach (var stage in Enum.GetValues<Stage>()) await Overstay(stage);
        foreach (var stage in Enum.GetValues<Stage>())
            foreach (var outcome in new[] { TaskStatus.RanToCompletion, TaskStatus.Faulted, TaskStatus.Canceled })
                await CancelDuring(stage, outcome);
        foreach (bool cancel in new[] { false, true }) await PendingWrite(cancel);
        Console.WriteLine("18 shared body budget checks passed.");
    }

    // One peer holds two bytes. The other server must see that charge, and
    // must see it go when the exchange completes or the peer disappears.
    static async Task Between(string name, IServer first, IServer second)
    {
        var budget = new RequestBodyBudget(4);
        first.Start(Options(budget), Ok);
        second.Start(Options(budget), Ok);
        try
        {
            foreach (bool complete in new[] { true, false })
            {
                using (var holder = await first.Send(Two))
                {
                    await Expect(name, holder, Grant);
                    using (var other = await second.Send(Chunks)) await Expect(name + ", chunks need three", other, Refusal);
                    if (budget.Available != 2) throw new InvalidDataException($"{name}: {budget.Available} bytes free, expected 2");
                    using (var other = await second.Send("GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"))
                        await Expect(name + ", no body", other, Reply);
                    using (var other = await second.Send(Two))
                    {
                        await Expect(name + ", two fit", other, Grant);
                        await other.GetStream().WriteAsync("ab"u8.ToArray());
                        await Expect(name + ", second reply", other, Reply);
                    }
                    if (complete)
                    {
                        await holder.GetStream().WriteAsync("ab"u8.ToArray());
                        await Expect(name + ", reply", holder, Reply);
                    }
                }
                await Free(name + (complete ? " after completion" : " after an abort"), budget);
                using var whole = await second.Send(Three);
                await Expect(name + ", whole request", whole, Grant);
                await whole.GetStream().WriteAsync("abc"u8.ToArray());
                await Expect(name + ", whole reply", whole, Reply);
                whole.Close();
                await Free(name + " after reuse", budget);
            }
        }
        finally
        {
            await first.Stop();
            await second.Stop();
        }
    }

    // The default and two distinct instances both keep servers independent.
    static async Task Separate()
    {
        foreach (bool explicitly in new[] { false, true })
        {
            Listener first = new(), second = new();
            first.Start(Options(explicitly ? new(4) : null), Ok);
            second.Start(Options(explicitly ? new(4) : null), Ok);
            using (var one = await first.Send(Three))
            using (var two = await second.Send(Three))
            {
                await Expect("separate, first", one, Grant);
                await Expect("separate, second", two, Grant);
            }
            await first.Stop();
            await second.Stop();
        }
    }

    // A listener that gives up on a stuck upload returns its charge to the
    // listeners that are still running.
    static async Task Stopped()
    {
        var budget = new RequestBodyBudget(4);
        Listener stopping = new(), running = new();
        stopping.Start(Options(budget), Ok);
        running.Start(Options(budget), Ok);
        using var stuck = await stopping.Send(Three);
        await Expect("stopping, stuck", stuck, Grant);
        using (var refused = await running.Send(Three)) await Expect("stopping, before", refused, Refusal);
        await stopping.Stop();
        await Free("a stopped listener", budget);
        using (var admitted = await running.Send(Three)) await Expect("stopping, after", admitted, Grant);
        await running.Stop();
        await Free("both stopped listeners", budget);
    }

    // The application owns storage on this path. The budget stays untouched.
    static async Task Streaming()
    {
        var budget = new RequestBodyBudget(4);
        using var client = new TcpClient();
        using var server = await Pair(client);
        var serving = HttpServer.ServeConnectionAsync(server.GetStream(), Options(budget), async (_, body, _) =>
        {
            if (budget.Available != 4) throw new InvalidDataException("A streaming body took a reservation");
            await body.DrainAsync();
            return HttpResponse.Text("ok");
        });
        await client.GetStream().WriteAsync(Encoding.ASCII.GetBytes(Three.Replace("Expect: 100-continue\r\n", "") + "abc"));
        await Expect("streaming", client, Reply);
        await serving;
    }

    // Many uploads compete across four listeners. Handlers count the bytes
    // they hold together, independently of the budget's own counter.
    static async Task Load()
    {
        var budget = new RequestBodyBudget(7);
        long held = 0, most = 0;
        int served = 0, refused = 0;
        var servers = Enumerable.Range(0, 4).Select(_ => new Listener()).ToArray();
        foreach (var server in servers) server.Start(Options(budget), async (request, _) =>
        {
            long now = Interlocked.Add(ref held, request.Body.Length);
            long seen = Volatile.Read(ref most);
            while (now > seen) seen = Interlocked.CompareExchange(ref most, now, seen);
            await Task.Delay(1);
            Interlocked.Add(ref held, -request.Body.Length);
            return HttpResponse.Text("ok");
        });
        await Parallel.ForEachAsync(Enumerable.Range(0, 400), new ParallelOptions { MaxDegreeOfParallelism = 16 }, async (i, _) =>
        {
            using var peer = await servers[i % 4].Send(i % 3 == 0 ? Chunks : Two);
            string status = await Status(peer);
            if (status == Refusal) { Interlocked.Increment(ref refused); return; }
            if (status != Grant) throw new InvalidDataException($"load: {status}");
            await peer.GetStream().WriteAsync(Encoding.ASCII.GetBytes(i % 3 == 0 ? "3\r\nabc\r\n0\r\n\r\n" : "ab"));
            await Expect("load", peer, Reply);
            Interlocked.Increment(ref served);
        });
        await Free("load", budget);
        foreach (var server in servers) await server.Stop();
        if (most > 7 || served == 0 || refused == 0 || served + refused != 400)
            throw new InvalidDataException($"load: held {most} of 7, served {served}, refused {refused}");
    }

    enum Stage { Handler, Producer }

    // The application keeps the request body and ignores its deadline. The
    // peer is gone, but the bytes are not, so they must stay charged.
    static async Task Overstay(Stage stage)
    {
        var budget = new RequestBodyBudget(4);
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var brief = TimeSpan.FromMilliseconds(150);
        Listener server = new();
        server.Start(Options(budget) with
        {
            HandlerTimeout = brief, WriteTimeout = brief
        }, async (request, _) =>
        {
            if (request.Path != "/keep") return HttpResponse.Text("ok");
            if (stage == Stage.Producer) return HttpResponse.Stream(async (_, _) => await Keep());
            await Keep();
            return HttpResponse.Text("late");

            async Task Keep()
            {
                await release.Task;
                GC.KeepAlive(request);
            }
        });
        using (var gone = await server.Send(
            "POST /keep HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\n\r\nabc"))
        {
            // Read to EOF, or to the reset that follows a failed response.
            using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            byte[] rest = new byte[1024];
            try { while (await gone.GetStream().ReadAsync(rest, limit.Token) != 0) { } }
            catch (IOException) { }
        }
        // Give the finished exchange time to return a charge it should keep.
        await Task.Delay(brief);
        string name = $"kept by a {stage.ToString().ToLowerInvariant()}";
        if (budget.Available != 1) throw new InvalidDataException($"{name}: {budget.Available} bytes free, expected 1");
        using (var other = await server.Send(Two)) await Expect(name, other, Refusal);
        using (var other = await server.Send("GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"))
            await Expect(name + ", no body", other, Reply);
        release.SetResult();
        await Free(name + ", then released", budget);
        using (var other = await server.Send(Three)) await Expect(name + ", then released", other, Grant);
        await server.Stop();
    }

    static readonly TimeSpan Limit = TimeSpan.FromSeconds(5);

    sealed class Upload(bool pauseEnd = false) : TestConnection(
        "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\nConnection: close\r\n\r\nabc"u8.ToArray())
    {
        public readonly TaskCompletionSource Writing = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public string Reply => Encoding.ASCII.GetString(output.WrittenSpan);

        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
        {
            if (pauseEnd && bytes.Span.SequenceEqual("0\r\n\r\n"u8))
            {
                Writing.SetResult();
                await Release.Task;
            }
            await base.WriteAsync(bytes, token);
        }
    }

    static async Task Cancelled(Task serving)
    {
        try { await serving.WaitAsync(Limit); }
        catch (OperationCanceledException) { return; }
        throw new InvalidDataException("The host cancelled an exchange that reported success");
    }

    // End the exchange before allowing the application to touch the body again.
    // Normal return, a late fault and task cancellation all end ownership.
    static async Task CancelDuring(Stage stage, TaskStatus outcome)
    {
        var budget = new RequestBodyBudget(4);
        using var peer = new Upload();
        using var stop = new CancellationTokenSource();
        var respond = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var entered = new TaskCompletionSource<Task>(TaskCreationOptions.RunContinuationsAsynchronously);
        var failure = new InvalidOperationException("late application failure");
        string name = $"cancelled {stage}, outcome={outcome}";

        async Task<HttpResponse> Resume(HttpRequest request, CancellationToken token)
        {
            await peer.Release.Task;
            if (!token.IsCancellationRequested || budget.Available != 1 || !request.Body.Span.SequenceEqual("abc"u8))
                throw new InvalidDataException($"{name}: lost cancellation, reservation or request data");
            if (outcome == TaskStatus.Faulted) throw failure;
            if (outcome == TaskStatus.Canceled) token.ThrowIfCancellationRequested();
            return new HttpResponse(200);
        }

        Task<HttpResponse> Start(HttpRequest request, CancellationToken token)
        {
            var task = Resume(request, token);
            entered.SetResult(task);
            return task;
        }

        // Suspend the handler first. The producer's pending task must take
        // over from the completed handler when the exchange is cancelled.
        async ValueTask<HttpResponse> StreamReply(HttpRequest request)
        {
            await respond.Task;
            return HttpResponse.Stream((_, ct) => new ValueTask(Start(request, ct)));
        }

        var serving = HttpServer.ServeConnectionAsync(peer, Options(budget), (request, token) =>
            stage == Stage.Handler ? new ValueTask<HttpResponse>(Start(request, token)) : StreamReply(request), stop.Token);
        if (stage == Stage.Producer) respond.SetResult();
        var pending = await entered.Task.WaitAsync(Limit);
        stop.Cancel();
        await Cancelled(serving);
        string committed = peer.Reply;
        if (pending.IsCompleted || budget.Available != 1 ||
            (stage == Stage.Handler ? committed != "" : !committed.StartsWith(Reply) ||
                !committed.EndsWith("Transfer-Encoding: chunked\r\n\r\n")))
            throw new InvalidDataException($"{name}: wrong state at exchange end");

        peer.Release.SetResult();
        try { await pending.WaitAsync(Limit); }
        catch (InvalidOperationException error) when (error == failure) { }
        catch (OperationCanceledException) when (outcome == TaskStatus.Canceled) { }
        if (pending.Status != outcome) throw new InvalidDataException($"{name}: got {pending.Status}");
        await Free(name, budget);
        if (peer.Reply != committed) throw new InvalidDataException($"{name}: wrote after cancellation");
    }

    // Reverse the order. The producer has returned, but the exchange still
    // owns the charge until the transport finishes the terminal chunk.
    static async Task PendingWrite(bool cancel)
    {
        var budget = new RequestBodyBudget(4);
        using var peer = new Upload(pauseEnd: true);
        using var stop = new CancellationTokenSource();
        bool produced = false;
        var response = HttpResponse.Stream((_, _) => { produced = true; return ValueTask.CompletedTask; });
        var serving = HttpServer.ServeConnectionAsync(peer, Options(budget), (_, _) => ValueTask.FromResult(response), stop.Token);
        await peer.Writing.Task.WaitAsync(Limit);
        if (cancel) stop.Cancel();
        if (!produced || serving.IsCompleted || budget.Available != 1)
            throw new InvalidDataException("Lost the reservation before the final write completed");
        peer.Release.SetResult();
        if (cancel) await Cancelled(serving);
        else await serving.WaitAsync(Limit);
        if (budget.Available != 4 || peer.Reply.EndsWith("0\r\n\r\n") == cancel)
            throw new InvalidDataException("Wrong charge or terminal chunk after transport completion");
    }

    static void Validation()
    {
        foreach (var options in new[]
        {
            Options(new(2)),
            Options(null) with { MaxBufferedBodyBytes = 2 }
        })
            try
            {
                _ = HttpServer.ListenAsync(options, Ok, new CancellationToken(true));
                throw new InvalidDataException("A budget below one request was accepted");
            }
            catch (ArgumentOutOfRangeException) { }
        try
        {
            _ = new RequestBodyBudget(-1);
            throw new InvalidDataException("A negative budget was accepted");
        }
        catch (ArgumentOutOfRangeException) { }
    }

    static async Task Expect(string name, TcpClient peer, string wanted)
    {
        string status = await Status(peer);
        if (status != wanted) throw new InvalidDataException($"{name}: {status}, expected {wanted}");
    }

    // Return the status and skip the rest of that head.
    static async Task<string> Status(TcpClient peer)
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var head = new StringBuilder();
        byte[] one = new byte[1];
        while (!head.ToString().EndsWith("\r\n\r\n"))
        {
            if (await peer.GetStream().ReadAsync(one, limit.Token) == 0) throw new InvalidDataException($"EOF after '{head}'");
            head.Append((char)one[0]);
        }
        return head.ToString(0, Grant.Length);
    }

    // The client can see a reply just before the server returns the charge.
    static async Task Free(string name, RequestBodyBudget budget)
    {
        var clock = Stopwatch.StartNew();
        while (budget.Available is var free && free != budget.Capacity)
        {
            if (free > budget.Capacity) throw new InvalidDataException($"More bytes free than the budget holds, {name}");
            if (clock.Elapsed > TimeSpan.FromSeconds(5))
                throw new InvalidDataException($"{name}: {budget.Available} of {budget.Capacity} bytes free");
            await Task.Delay(5);
        }
    }

    static async Task<TcpClient> Pair(TcpClient client)
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        await client.ConnectAsync((IPEndPoint)listener.LocalEndpoint);
        return await listener.AcceptTcpClientAsync();
    }

    interface IServer
    {
        void Start(ServerOptions options, RequestHandler handler);
        Task<TcpClient> Send(string head);
        Task Stop();
    }

    sealed class Listener : IServer
    {
        readonly CancellationTokenSource stop = new();
        int port;
        Task? running;

        public void Start(ServerOptions options, RequestHandler handler)
        {
            port = MetricsChecks.FreePort();
            running = HttpServer.ListenGracefullyAsync(options with { Port = port }, handler, stop.Token);
        }

        public async Task<TcpClient> Send(string head)
        {
            var peer = new TcpClient();
            await peer.ConnectAsync(IPAddress.Loopback, port);
            await peer.GetStream().WriteAsync(Encoding.ASCII.GetBytes(head));
            return peer;
        }

        public Task Stop()
        {
            stop.Cancel();
            return running!;
        }
    }

    // One ServeConnectionAsync call per connection, as a custom host would.
    sealed class Hosted : IServer
    {
        readonly List<Task> running = [];
        ServerOptions? options;
        RequestHandler? handler;

        public void Start(ServerOptions options, RequestHandler handler) => (this.options, this.handler) = (options, handler);

        public async Task<TcpClient> Send(string head)
        {
            var peer = new TcpClient();
            running.Add(Serve(await Pair(peer)));
            await peer.GetStream().WriteAsync(Encoding.ASCII.GetBytes(head));
            return peer;
        }

        async Task Serve(TcpClient server)
        {
            using (server)
                try { await HttpServer.ServeConnectionAsync(server.GetStream(), options!, handler!); }
                catch (Exception error) when (error is IOException or SocketException) { }
        }

        public Task Stop() => Task.WhenAll(running);
    }
}
