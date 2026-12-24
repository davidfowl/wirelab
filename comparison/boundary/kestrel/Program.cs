using System.Net;
using Microsoft.AspNetCore.Server.Kestrel.Core;

var builder = WebApplication.CreateSlimBuilder();
builder.Logging.ClearProviders();
builder.WebHost.ConfigureKestrel(options =>
    options.Listen(IPAddress.Loopback, int.Parse(args[0]), endpoint => endpoint.Protocols = HttpProtocols.Http1));

var app = builder.Build();
var items = new System.Collections.Concurrent.ConcurrentDictionary<string, byte[]>();
app.MapPut("/{key}", async (string key, HttpRequest request) =>
{
    using var data = new MemoryStream();
    await request.Body.CopyToAsync(data, request.HttpContext.RequestAborted);
    if (request.SupportsTrailers() && request.GetTrailer("X-Note") == "end")
        request.HttpContext.Response.Headers["X-Observed-Note"] = "yes";
    var bytes = data.ToArray();
    if (items.TryAdd(key, bytes))
        return Results.StatusCode(201);
    items[key] = bytes;
    return Results.NoContent();
});
app.MapGet("/{key}", (string key) => Results.Bytes(items[key]));
await app.RunAsync();
