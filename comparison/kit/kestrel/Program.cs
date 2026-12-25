// Loopback adapter for the public Kestrel comparison.
using System.Buffers;
using System.Net;
using System.Reflection;
using Microsoft.AspNetCore.Server.Kestrel.Core;

if (args is ["--version"])
{
    var kestrel = typeof(KestrelServerOptions).Assembly;
    Console.WriteLine(kestrel.GetCustomAttribute<AssemblyInformationalVersionAttribute>().InformationalVersion);
    return;
}

bool shutdown = args[0] == "--shutdown";
bool reading = args[0] == "--request-body";
var builder = WebApplication.CreateSlimBuilder();
builder.Logging.ClearProviders();
builder.WebHost.ConfigureKestrel(options =>
{
    if (shutdown) options.Limits.MaxConcurrentConnections = 3;
    int port = reading ? 0 : int.Parse(args[shutdown ? 1 : 0]);
    options.Listen(IPAddress.Loopback, port, endpoint => endpoint.Protocols = HttpProtocols.Http1);
});
var app = builder.Build();

if (shutdown)
{
    await Shutdown.RunAsync(app, args[1..]);
    return;
}
if (reading)
{
    await RequestBody.RunAsync(app, args[1]);
    return;
}

app.Run(async context =>
{
    var request = context.Request;
    var response = context.Response;
    bool head = HttpMethods.IsHead(request.Method);

    async Task Write(string text)
    {
        await response.WriteAsync(text);
        await response.Body.FlushAsync();
    }

    async Task Pair()
    {
        await Write("a");
        await Write("");
        await Write("\r\n");
    }

    switch (request.Path.Value)
    {
        case "/":
            response.ContentLength = 12;
            if (!head) await response.WriteAsync("Hello World!");
            break;
        case "/ok":
            response.ContentLength = 0;
            break;
        case "/echo":
            // The storage profile observes request trailers before committing headers.
            var data = new ArrayBufferWriter<byte>();
            int count;
            while ((count = await request.Body.ReadAsync(data.GetMemory())) > 0)
                data.Advance(count);
            if (request.CheckTrailersAvailable() && request.GetTrailer("X-Note") == "end")
                response.Headers["X-Observed-Note"] = "yes";
            response.ContentLength = data.WrittenCount;
            await response.Body.WriteAsync(data.WrittenMemory);
            break;
        case "/stream":
            if (!head) await Pair();
            break;
        case "/stream/fixed":
            response.ContentLength = 3;
            if (!head) await Pair();
            break;
        case "/stream/empty":
            await Write("");
            break;
        case "/stream/short":
            response.ContentLength = 3;
            await Write("a");
            break;
        case "/stream/over":
            // Ignore both failures, as the profile asks.
            response.ContentLength = 2;
            await Write("a");
            foreach (var text in new[] { "bc", "b" })
                try { await Write(text); } catch (InvalidOperationException) { }
            break;
        case "/stream/fail":
            await Write("a");
            context.Abort();
            break;
        case "/stream/tail":
        case "/stream/tail-short":
            bool offered = request.Headers.TE == "trailers" && response.SupportsTrailers();
            if (offered) response.DeclareTrailer("X-End");
            else response.ContentLength = 3;
            if (request.Path.Value == "/stream/tail") await Pair();
            else await Write("a");
            if (offered) response.AppendTrailer("X-End", "yes");
            break;
        default:
            response.StatusCode = 404;
            break;
    }
});
await app.RunAsync();
