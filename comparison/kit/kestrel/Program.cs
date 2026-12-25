// Conformance kit adapter over Kestrel for the server, storage and stream profiles.
// NOT BUILT OR RUN YET. It was written on a machine without the .NET SDK.
using System.Net;
using Microsoft.AspNetCore.Server.Kestrel.Core;

var builder = WebApplication.CreateSlimBuilder();
builder.Logging.ClearProviders();
builder.WebHost.ConfigureKestrel(options =>
    options.Listen(IPAddress.Loopback, int.Parse(args[0]), endpoint => endpoint.Protocols = HttpProtocols.Http1));
var app = builder.Build();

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
            using (var data = new MemoryStream())
            {
                try
                {
                    await request.Body.CopyToAsync(data);
                }
                catch (BadHttpRequestException)
                {
                    response.StatusCode = 400;
                    response.ContentLength = 0;
                    break;
                }
                if (request.CheckTrailersAvailable() && request.GetTrailer("X-Note") == "end")
                    response.Headers["X-Observed-Note"] = "yes";
                response.ContentLength = data.Length;
                await response.Body.WriteAsync(data.GetBuffer().AsMemory(0, (int)data.Length));
            }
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
