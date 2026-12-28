using Http11;
using System.Net;

if (args is ["--early-grace"])
{
    await EarlyGrace.Run();
    return;
}

bool mixedStop = args is ["--mixed-stop", _, _, _];
var options = new ServerOptions
{
    Address = IPAddress.Loopback,
    Port = int.Parse(mixedStop ? args[1] : args.Single()),
    MaxBodyBytes = 4,
    MaxBufferedBodyBytes = 4,
    BodyTimeout = TimeSpan.FromSeconds(20),
    WriteTimeout = TimeSpan.FromSeconds(20)
};

var ok = new HttpResponse(200, "ok"u8.ToArray());
var large = HttpResponse.Stream(async (body, _) =>
{
    for (int i = 0; i < 128; i++)
    {
        await body.WriteAsync(64 * 1024, static piece =>
        {
            piece.Fill((byte)'x');
            return piece.Length;
        });
    }
});

ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken cancellation) =>
    ValueTask.FromResult((request.Method, request.Path) switch
    {
        ("GET", "/pieces/large") => large,
        ("GET" or "POST", "/ok") => ok,
        _ => new HttpResponse(404)
    });

if (!mixedStop)
{
    await HttpServer.ListenAsync(options, Handle);
    return;
}

// Only the budget crosses listener generations. Recreating it would hide
// credit left outstanding by an exchange interrupted at the grace deadline.
var budget = new RequestBodyBudget(options.MaxBufferedBodyBytes);
options = options with { BodyBudget = budget, ShutdownTimeout = TimeSpan.FromMilliseconds(int.Parse(args[2])) };
int generations = int.Parse(args[3]);
ArgumentOutOfRangeException.ThrowIfLessThan(generations, 1);
for (int generation = 0; generation < generations; generation++)
{
    if (generation > 0 && Console.ReadLine() != "restart")
        throw new InvalidDataException("Expected restart.");

    var metrics = new ServerMetrics();
    using var stop = new CancellationTokenSource();
    var serving = HttpServer.ListenGracefullyAsync(options with { Metrics = metrics }, Handle, stop.Token);
    if (serving.IsCompleted) await serving; // Surface a bind failure before announcing readiness.
    Console.WriteLine($"ready {budget.Available}");

    string? command;
    while ((command = Console.ReadLine()) == "credit")
        Console.WriteLine($"credit {budget.Available}");
    if (command != "stop") throw new InvalidDataException("Expected credit or stop.");

    stop.Cancel();
    var result = await serving;
    long total = Enum.GetValues<ExchangeOutcome>().Sum(outcome => metrics[outcome]);
    Console.WriteLine($"stopped {result} {budget.Available} {metrics[ExchangeOutcome.Completed]} " +
                      $"{metrics[ExchangeOutcome.Cancelled]} {metrics[ExchangeOutcome.Overloaded]} {total}");
}
