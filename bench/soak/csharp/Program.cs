using Http11;

// port, workers, budget, optional --outcomes. Report only after draining on stdin EOF.
int port = int.Parse(args[0]), workers = int.Parse(args[1]);
var budget = new RequestBodyBudget(long.Parse(args[2]));
using var stop = new CancellationTokenSource();
var brief = TimeSpan.FromSeconds(2);
var options = new ServerOptions
{
    Metrics = args is [_, _, _, "--outcomes"] ? new ServerMetrics() : null,
    Port = port, MaxConnections = workers, Backlog = 1024, MaxBodyBytes = 4 << 20, BodyBudget = budget,
    HeaderTimeout = brief, BodyTimeout = brief, HandlerTimeout = brief, WriteTimeout = brief, ShutdownTimeout = brief
};
var serving = HttpServer.ListenGracefullyAsync(options, async (request, token) =>
{
    await Task.CompletedTask;
    if (request.Path == "/free") return HttpResponse.Text(budget.Available.ToString());
    if (request.Path == "/settle") GC.Collect(2, GCCollectionMode.Aggressive, true, true);
    if (request.Path == "/sum")
    {
        uint sum = 0;
        foreach (byte b in request.Body.Span) sum = sum * 31 + b;
        return HttpResponse.Text($"{request.Body.Length} {sum}");
    }
    // Byte i of a download is i modulo 251, so a gap or repeat shows.
    if (request.Path.StartsWith("/bytes/") && int.TryParse(request.Path.AsSpan(7), out int size))
        return HttpResponse.Stream(async (body, _) =>
        {
            // #4. One writer per response. Each awaited write finishes using
            // the current offset before the next segment advances it.
            int at = 0;
            ResponseBodyWriter fill = span =>
            {
                for (int i = 0; i < span.Length; i++)
                    span[i] = (byte)((at + i) % 251);
                return span.Length;
            };
            while (at < size)
            {
                int take = Math.Min(16384, size - at);
                await body.WriteAsync(take, fill);
                at += take;
            }
        }, size);
    return HttpResponse.Text(request.QueryString);
}, stop.Token);
_ = Task.Run(() => { Console.In.ReadToEnd(); stop.Cancel(); });
if (await serving != ShutdownResult.Drained)
{
    Console.Error.WriteLine("The soak server did not drain before grace expired.");
    return 1;
}
if (options.Metrics is { } metrics)
{
    foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
        Console.WriteLine($"total {outcome} {metrics[outcome]}");
}
Console.WriteLine("stopped");
return 0;
