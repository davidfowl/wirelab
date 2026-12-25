using System.Text;
using Http11;

// One process, independent hosted connections, the same four-byte budget.
static class Program
{
    static readonly TimeSpan Limit = TimeSpan.FromSeconds(5);
    const string Grant = "HTTP/1.1 100 Continue\r\n\r\n";

    static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidDataException(message);
    }

    static ServerOptions Options(RequestBodyBudget budget) => new() { BodyBudget = budget, MaxBodyBytes = 3 };

    static byte[] Head(int length, bool expect = false) => Encoding.ASCII.GetBytes(
        "POST / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n" +
        (expect ? "Expect: 100-continue\r\n" : "") + $"Content-Length: {length}\r\n\r\n");

    class Peer(byte[] input) : TestConnection(input)
    {
        public string Reply => Encoding.ASCII.GetString(output.WrittenSpan);
    }

    // The contender supplies no payload until Continue has actually been written.
    sealed class Contender(string content) : Peer(Head(content.Length, true))
    {
        bool sent;
        public override ValueTask<int> ReadAsync(Memory<byte> destination, CancellationToken token = default)
        {
            int n = Read(destination.Span);
            if (n != 0) return new(n);
            Require(!sent && Reply == Grant, "Unexpected body read before Continue or after payload");
            sent = true;
            return new(Encoding.ASCII.GetBytes(content, destination.Span));
        }
    }

    static async Task Compete(RequestBodyBudget budget, string body, bool admit)
    {
        using var peer = new Contender(body);
        long before = budget.Available;
        int calls = 0;
        await HttpServer.ServeConnectionAsync(peer, Options(budget), (request, _) =>
        {
            calls++;
            Require(budget.Available == before - body.Length, "Contender was not charged");
            Require(request.Body.Span.SequenceEqual(Encoding.ASCII.GetBytes(body)), "Wrong contender body");
            return ValueTask.FromResult(new HttpResponse(200));
        }).WaitAsync(Limit);
        string prefix = admit ? Grant + "HTTP/1.1 200 OK\r\nDate: " : "HTTP/1.1 503 \r\nDate: ";
        string suffix = "\r\nConnection: close\r\nContent-Length: 0\r\n\r\n";
        Require(peer.Reply.StartsWith(prefix, StringComparison.Ordinal) &&
                peer.Reply.EndsWith(suffix, StringComparison.Ordinal) &&
                peer.Reply.Length == prefix.Length + 29 + suffix.Length && calls == (admit ? 1 : 0),
                $"Wrong contender outcome for {body.Length} bytes: {peer.Reply}");
        Require(budget.Available == before, "Contender changed another connection's reservation");
    }

    static async Task Cancelled(Task operation)
    {
        try { await operation.WaitAsync(Limit); }
        catch (OperationCanceledException) when (operation.IsCanceled) { return; }
        throw new InvalidDataException("Expected cancellation");
    }

    static async Task Refund(RequestBodyBudget budget, long expected)
    {
        // ReturnAfterAsync may run on another thread after application completion.
        using var timeout = new CancellationTokenSource(Limit);
        while (budget.Available < expected) await Task.Delay(1, timeout.Token);
        Require(budget.Available == expected, "Excess refund");
    }

    sealed class Guarded(byte[] payload) : Peer([.. Head(payload.Length), .. payload])
    {
        public readonly TaskCompletionSource Writing = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
        {
            if (bytes.Span.SequenceEqual(payload))
            {
                Writing.SetResult();
                await Release.Task.WaitAsync(Limit);
                Require(bytes.Span.SequenceEqual(payload) && token.IsCancellationRequested,
                        "Lost pending payload or cancellation");
            }
            await base.WriteAsync(bytes, token);
        }
    }

    static async Task BothOwners(bool producerFirst, bool shared)
    {
        var budget = new RequestBodyBudget(4);
        byte[] payload = shared ? "ab"u8.ToArray() : "abc"u8.ToArray();
        int residual = shared ? 0 : 1;
        using var peer = new Guarded(payload);
        using var survivor = new Peer([.. Head(2), .. "cd"u8]);
        var finish = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        Task other = shared ? HttpServer.ServeConnectionAsync(survivor, Options(budget), async (request, token) =>
        {
            await finish.Task.WaitAsync(Limit);
            Require(!token.IsCancellationRequested && request.Body.Span.SequenceEqual("cd"u8),
                    "Lost survivor during producer cleanup");
            return new HttpResponse(200, request.Body);
        }) : Task.CompletedTask;
        using var stop = new CancellationTokenSource();
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        Task? application = null, write = null;

        async Task Hold(HttpRequest request, CancellationToken token)
        {
            await release.Task.WaitAsync(Limit);
            Require(token.IsCancellationRequested && request.Body.Span.SequenceEqual(payload),
                    "Producer lost cancellation or its request body");
        }

        Task serving = HttpServer.ServeConnectionAsync(peer, Options(budget), (request, _) =>
            ValueTask.FromResult(HttpResponse.Stream((writer, token) =>
            {
                // Deliberately separate the producer's lifetime from its one outstanding write.
                application = Hold(request, token);
                write = writer.WriteAsync(request.Body).AsTask();
                return new ValueTask(application);
            }, contentLength: payload.Length)), stop.Token);

        await peer.Writing.Task.WaitAsync(Limit);
        Task producer = application ?? throw new InvalidDataException("Missing producer");
        Task transport = write ?? throw new InvalidDataException("Missing write");
        string committed = peer.Reply;
        Require(committed.StartsWith("HTTP/1.1 200 OK\r\n") && committed.EndsWith($"Content-Length: {payload.Length}\r\n\r\n"),
                "Expected only the committed head");
        stop.Cancel();
        Require(!transport.IsCompleted && !producer.IsCompleted && !serving.IsCompleted && budget.Available == residual,
                "Unexpected initial ownership");
        await Compete(budget, "xy", false);

        if (!shared) await Compete(budget, "x", true);

        if (producerFirst)
        {
            release.SetResult();
            await producer.WaitAsync(Limit);
            Require(!transport.IsCompleted && !serving.IsCompleted && budget.Available == residual,
                    "Refund while writer held the body");
            await Compete(budget, "xy", false);
            if (!shared) await Compete(budget, "x", true);
            peer.Release.SetResult();
        }
        else
        {
            peer.Release.SetResult();
            await Cancelled(transport);
            await Cancelled(serving);
            // Probe on the wire before consulting the free counter.
            await Compete(budget, "xy", false);
            if (!shared) await Compete(budget, "x", true);
            Require(!producer.IsCompleted && budget.Available == residual, "Refund while producer held the body");
            release.SetResult();
        }
        await producer.WaitAsync(Limit);
        await Cancelled(transport);
        await Cancelled(serving);
        if (shared)
        {
            await Refund(budget, 2);
            await Compete(budget, "xyz", false);
            await Compete(budget, "xy", true);
            finish.SetResult();
            await other.WaitAsync(Limit);
            Require(survivor.Reply.EndsWith("Content-Length: 2\r\n\r\ncd"), "Survivor lost its body");
        }
        await Refund(budget, 4);
        await Compete(budget, "xyz", true);
        Require(peer.Reply == committed, "Unexpected bytes after cancellation");
        Console.WriteLine($"producerFirst={producerFirst} shared={shared} remaining={residual} final={budget.Available} reuse=200");
    }

    static async Task TwoHolders()
    {
        var budget = new RequestBodyBudget(4);
        using var stopped = new Peer([.. Head(2), .. "ab"u8]);
        using var survivor = new Peer([.. Head(2), .. "cd"u8]);
        using var stop = new CancellationTokenSource();
        var first = new TaskCompletionSource<HttpResponse>(TaskCreationOptions.RunContinuationsAsynchronously);
        var second = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        int calls = 0;
        Task a = HttpServer.ServeConnectionAsync(stopped, Options(budget), (request, _) =>
        {
            calls++;
            Require(request.Body.Span.SequenceEqual("ab"u8), "Wrong first request");
            return new ValueTask<HttpResponse>(first.Task);
        }, stop.Token);
        Task b = HttpServer.ServeConnectionAsync(survivor, Options(budget), async (request, token) =>
        {
            calls++;
            await second.Task.WaitAsync(Limit);
            Require(!token.IsCancellationRequested && request.Body.Span.SequenceEqual("cd"u8) &&
                    budget.Available == 2, "Lost survivor or its charge");
            return new HttpResponse(200, request.Body);
        });
        Require(calls == 2 && budget.Available == 0, "Both handlers must hold their bodies");
        stop.Cancel();
        await Cancelled(a);
        Require(budget.Available == 0, "Refund before stopped handler returned");
        first.SetResult(new HttpResponse(200));
        await Refund(budget, 2);
        await Compete(budget, "xyz", false);
        await Compete(budget, "xy", true);
        Require(!b.IsCompleted && budget.Available == 2, "Survivor lost its reservation");
        second.SetResult();
        await b.WaitAsync(Limit);
        Require(stopped.Reply == "" && survivor.Reply.StartsWith("HTTP/1.1 200 OK\r\n") &&
                survivor.Reply.EndsWith("Content-Length: 2\r\n\r\ncd") && budget.Available == 4,
                "Wrong final state of independent connections");
        Console.WriteLine("two holders remaining=0,2 final=4 survivor=200");
    }

    public static async Task Main()
    {
        foreach (bool shared in new[] { true, false })
        {
            await BothOwners(true, shared);
            await BothOwners(false, shared);
        }
        await TwoHolders();
    }
}
