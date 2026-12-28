using System.Net;
using System.Net.Sockets;
using Http11;

static partial class Sockets
{
    public static async Task Projected()
    {
        var plan = HeaderProjection.None.ForPath("/a", HeaderProjection.Select("X-Id"));
        var replacement = HeaderProjection.Select("Host");
        var budget = new RequestBodyBudget(3);
        var outcomes = new ServerMetrics();
        var options = Options with { Port = 0, Backlog = 0, MaxBodyBytes = 3, BodyBudget = budget, Metrics = outcomes };
        int calls = 0;
        ProjectedRequestHandler Echo(string generation) => (request, _) =>
        {
            Interlocked.Increment(ref calls);
            if (request.SelectedHeaders is not [var field] || !request.Values(field.Name).MoveNext())
                throw new InvalidDataException("Expected exactly one projected field");
            if (request.Method == "POST" && !request.Body.Span.SequenceEqual("abc"u8))
                throw new InvalidDataException("Lost the admitted body");
            return new(HttpResponse.Text($"{generation}:{request.Path}:{field.Name}={field.Value}"));
        };

        // Bind options apply only when the library owns the listener.
        var cancelled = new CancellationToken(true);
        try
        {
            await HttpServer.ListenProjectedGracefullyAsync(options, plan, Echo("A"), cancelled);
            throw new InvalidDataException("Accepted an invalid bind port");
        }
        catch (ArgumentOutOfRangeException ex) when (ex.ParamName == nameof(ServerOptions.Port)) { }

        await Drained(HttpServer.ListenProjectedGracefullyAsync(Options, plan, Echo("A"), cancelled));
        using var listener = Listen();
        try
        {
            await HttpServer.ListenProjectedAsync(listener.Server, options with { MaxConnections = 0 },
                plan, Echo("A"), cancelled);
            throw new InvalidDataException("Borrowing skipped connection limits");
        }
        catch (ArgumentOutOfRangeException ex) when (ex.ParamName == nameof(ServerOptions.MaxConnections)) { }

        using var prepare = new CancellationTokenSource();
        using var stop = new CancellationTokenSource();
        using var stopOld = new CancellationTokenSource();
        var head = "POST /a HTTP/1.1\r\nHost: a\r\nX-Id: one\r\nConnection: close\r\nContent-Length: 3\r\nExpect: 100-continue\r\n"u8.ToArray();
        using var a = await Queue(listener, head);
        var old = HttpServer.ListenProjectedGracefullyAsync(listener.Server, options, plan, Echo("A"),
            prepare.Token, Preparation, stopOld.Token);
        await Accepted(listener, old);
        using var b = await Queue(listener, "GET /b HTTP/1.1\r\nHost: a\r\nX-Id: two\r\nConnection: close\r\n\r\n"u8.ToArray());
        prepare.Cancel();
        var next = HttpServer.ListenProjectedGracefullyAsync(listener.Server, options, replacement, Echo("B"), stop.Token);
        if (!await Reply(b, "B:/b:host=a")) throw new InvalidDataException("Lost queued fallback");
        await a.GetStream().WriteAsync(End);
        await ExpectContinue(a);
        stopOld.Cancel();

        // The old admission still owns all three bytes during drain. The
        // replacement must refuse a fallback upload without inviting a body.
        using var retry = new TcpClient();
        await retry.ConnectAsync((IPEndPoint)listener.LocalEndpoint).WaitAsync(Watchdog);
        await retry.GetStream().WriteAsync("POST /b HTTP/1.1\r\nHost: a\r\nContent-Length: 1\r\nExpect: 100-continue\r\nConnection: close\r\n\r\n"u8.ToArray());
        using var reader = new StreamReader(retry.GetStream());
        string refused = await reader.ReadToEndAsync().WaitAsync(Watchdog);
        if (!refused.StartsWith("HTTP/1.1 503 ", StringComparison.Ordinal) || budget.Available != 0)
            throw new InvalidDataException("Projected listener lost the shared reservation");
        await a.GetStream().WriteAsync("abc"u8.ToArray());
        if (!await Reply(a, "A:/a:x-id=one")) throw new InvalidDataException("Lost prepared path");
        await Drained(old);
        stop.Cancel();
        await Drained(next);
        if (budget.Available != budget.Capacity || outcomes[ExchangeOutcome.Completed] != 2 ||
            outcomes[ExchangeOutcome.Overloaded] != 1)
            throw new InvalidDataException("Drained listeners must still report the refused upload");

        // Cancellation of an active listener must leave the unaccepted peer for the host.
        using var abort = new CancellationTokenSource();
        using var partial = await Queue(listener, Partial);
        var active = HttpServer.ListenProjectedAsync(listener.Server, options, plan, Echo("C"), abort.Token);
        await Accepted(listener, active);
        using var queued = await Queue(listener);
        abort.Cancel();
        try
        {
            await active.WaitAsync(Watchdog);
            throw new InvalidDataException("Lost immediate cancellation");
        }
        catch (OperationCanceledException ex) when (ex.CancellationToken == abort.Token) { }
        if (await Reply(partial, "?")) throw new InvalidDataException("Dispatched a partial request");
        using var accepted = await listener.AcceptTcpClientAsync().WaitAsync(Watchdog);
        if (calls != 2) throw new InvalidDataException("Unexpected projected dispatch count");
        Console.WriteLine("Projected handover, shared upload budget, outcomes and immediate stop passed.");
    }
}
