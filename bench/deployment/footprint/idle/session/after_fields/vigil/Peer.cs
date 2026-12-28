using System.Diagnostics;
using System.Text;
using Http11;

var limit = TimeSpan.FromSeconds(5);
foreach (bool cancel in new[] { false, true })
{
    var budget = new RequestBodyBudget(4);
    var options = new ServerOptions { BodyBudget = budget, MaxBodyBytes = 3 };
    using var stop = new CancellationTokenSource();
    int calls = 0;
    var start = Stopwatch.GetTimestamp();
    void Mark(string name, long value)
    {
        long ns = Stopwatch.GetElapsedTime(start).Ticks * 100;
        Console.WriteLine($"  {name}({value}) {ns}");
    }
    using var peer = new Held(() => Mark("settling", budget.Available));
    Console.WriteLine(cancel ? "cancel" : "complete");
    var serving = HttpServer.ServeConnectionAsync(peer, options, (request, _) =>
    {
        if (!request.Body.Span.SequenceEqual("abc"u8)) throw new InvalidDataException("body");
        calls++;
        return ValueTask.FromResult(HttpResponse.Stream((_, _) => ValueTask.CompletedTask));
    }, stop.Token);
    await peer.Reading.Task.WaitAsync(limit);
    Mark("reading", budget.Available);
    peer.Body.SetResult();
    await peer.Writing.Task.WaitAsync(limit);
    var beforeWrite = peer.Reply;
    Mark("writing", budget.Available);
    if (cancel)
    {
        stop.Cancel();
        Mark("cancelled", budget.Available);
    }
    async Task CheckAdmission(string phase)
    {
        using var probe = new Probe();
        int dispatched = 0;
        await HttpServer.ServeConnectionAsync(probe, options, (request, _) =>
        {
            if (!request.Body.Span.SequenceEqual("de"u8)) throw new InvalidDataException("probe body");
            dispatched++;
            return ValueTask.FromResult(new HttpResponse(200));
        }).WaitAsync(limit);
        if (dispatched != (probe.Status == 200 ? 1 : 0))
            throw new InvalidDataException("probe dispatch count");
        Mark(phase, probe.Status);
    }
    await CheckAdmission("during");
    if (serving.IsCompleted || calls != 1) throw new InvalidDataException("unexpected early return");
    peer.Release.SetResult();
    try
    {
        await serving.WaitAsync(limit);
        if (cancel) throw new InvalidDataException("missed cancellation");
    }
    catch (OperationCanceledException) when (cancel) { }
    if (!peer.Reply.StartsWith("HTTP/1.1 200 ", StringComparison.Ordinal))
        throw new InvalidDataException("missing response");
    if (peer.Reply != beforeWrite && peer.Reply != beforeWrite + "0\r\n\r\n")
        throw new InvalidDataException("partial or unexpected terminal write");
    Mark("terminal", peer.Reply == beforeWrite ? 0 : 1);
    Mark("returned", budget.Available);
    await CheckAdmission("after");
    if (budget.Available != budget.Capacity) throw new InvalidDataException("unbalanced budget");
}

sealed class Probe() : TestConnection(
    "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 2\r\nConnection: close\r\n\r\nde"u8.ToArray())
{
    public int Status => int.Parse(Encoding.ASCII.GetString(output.WrittenSpan).Split(' ')[1]);
}

sealed class Held(Action settling) : TestConnection(
    "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 3\r\nConnection: close\r\n\r\n"u8.ToArray())
{
    public readonly TaskCompletionSource Reading = New(), Body = New(), Writing = New(), Release = New();
    static TaskCompletionSource New() => new(TaskCreationOptions.RunContinuationsAsynchronously);
    public string Reply => Encoding.ASCII.GetString(output.WrittenSpan);
    int reads;

    public override async ValueTask<int> ReadAsync(Memory<byte> data, CancellationToken token = default)
    {
        if (++reads == 1) return await base.ReadAsync(data, token);
        if (reads != 2) throw new InvalidDataException("unexpected read");
        Reading.SetResult();
        await Body.Task.WaitAsync(token);
        "abc"u8.CopyTo(data.Span);
        return 3;
    }

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
    {
        if (data.Span.SequenceEqual("0\r\n\r\n"u8))
        {
            Writing.SetResult();
            await Release.Task;
            settling();
        }
        await base.WriteAsync(data, token);
    }
}
