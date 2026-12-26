using System.Net;
using System.Net.Sockets;
using Http11;

// Match the native Blood progress host. Each process serves one schedule.
const int Size = 8 * 1024 * 1024;
string mode = args.SingleOrDefault() ?? "echo";
using var stop = new CancellationTokenSource();
using var listener = new TcpListener(IPAddress.Loopback, 0);
var metrics = new ServerMetrics();
var options = new ServerOptions
{
    MaxConnections = 2,
    MaxBodyBytes = Size,
    ShutdownTimeout = TimeSpan.FromMilliseconds(250),
    WriteTimeout = TimeSpan.FromSeconds(mode == "blocked" ? 1 : 30),
    Metrics = metrics
};

async ValueTask Transfer(HttpRequestBody input, HttpResponseBody output, CancellationToken token)
{
    var bytes = new byte[Size];
    bytes.AsSpan().Fill((byte)'x');
    switch (mode)
    {
        case "read-first":
            await input.DrainAsync();
            await output.WriteAsync(bytes);
            break;
        case "write-first":
            await output.WriteAsync(bytes);
            await input.DrainAsync();
            break;
        default:
            await Task.WhenAll(input.DrainAsync().AsTask(), output.WriteAsync(bytes).AsTask());
            break;
    }
}

static async ValueTask Echo(HttpRequestBody input, HttpResponseBody output, CancellationToken token)
{
    var data = new byte[1];
    while (await input.ReadAsync(data) != 0)
    {
        await output.WriteAsync(data);
        await output.FlushAsync();
    }
}

async ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken token)
{
    if (request.Method == "POST")
        return HttpResponse.Duplex(request.Path == "/" ? Echo : Transfer);

    if (request.Path == "/stop")
        stop.Cancel();
    else
    {
        var expected = request.Path switch
        {
            "/timeout" => ExchangeOutcome.ResponseTimeout,
            "/rejected" => ExchangeOutcome.Rejected,
            _ => throw new InvalidDataException(request.Path)
        };
        // The peer won't drain the socket until the exchange has retired.
        using var wait = CancellationTokenSource.CreateLinkedTokenSource(token);
        wait.CancelAfter(TimeSpan.FromSeconds(3));
        while (metrics[expected] == 0)
            await Task.Delay(5, wait.Token);
    }
    return new HttpResponse(204);
}

listener.Start();
Console.WriteLine(((IPEndPoint)listener.LocalEndpoint).Port);
var result = await HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token);
foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
    if (outcome is not (ExchangeOutcome.Completed or ExchangeOutcome.Cancelled) && metrics[outcome] != 0)
        Console.WriteLine($"{outcome} {metrics[outcome]}");
var status = result == ShutdownResult.Drained ? "drained" : "expired";
Console.WriteLine($"{status} {metrics[ExchangeOutcome.Completed]} {metrics[ExchangeOutcome.Cancelled]}");
