using System.Net;
using System.Security.Cryptography;
using Microsoft.AspNetCore.Server.Kestrel.Core;

var builder = WebApplication.CreateSlimBuilder();
builder.Logging.ClearProviders();
builder.WebHost.ConfigureKestrel(options =>
    options.Listen(IPAddress.Loopback, int.Parse(args[0]), endpoint => endpoint.Protocols = HttpProtocols.Http1));

var app = builder.Build();
var items = new System.Collections.Concurrent.ConcurrentDictionary<string, byte[]>();
app.MapGet("/control/tails/{kind}", async (string kind, HttpResponse response) =>
{
    // HTTP/1.1 request trailer support and response trailer support are
    // separate features. Report what the public response API can write.
    bool supported = response.SupportsTrailers();
    response.Headers["X-Trailer-API"] = supported ? "available" : "unavailable";
    if (kind == "names")
    {
        if (supported)
        {
            response.DeclareTrailer("X-Zone");
            response.DeclareTrailer("X-Note");
        }
        else response.ContentLength = 3;
        await response.WriteAsync("abc");
        if (supported)
        {
            response.AppendTrailer("X-Zone", "west");
            response.AppendTrailer("X-Note", "red, blue");
            response.AppendTrailer("x-zone", "east");
        }
        return;
    }
    response.Headers["X-Note"] = "start";
    if (supported) response.DeclareTrailer("X-Note");
    else response.ContentLength = kind == "body" ? 3 : 0;
    if (kind == "body") await response.WriteAsync("abc");
    if (supported) response.AppendTrailer("X-Note", "end");
});
app.MapMethods("/control/links", ["GET", "HEAD"], (HttpResponse response) =>
{
    response.Headers.Append("X-Label", "  red:blue  ");
    response.Headers.Append("Link", "</a>; rel=first; title=\"a,b\"");
    response.Headers.Append("Link", "</b>; rel=last; title=\"c:d\"");
    return Results.Bytes("abc"u8.ToArray());
});
app.MapGet("/control/reset", () => Results.StatusCode(StatusCodes.Status205ResetContent));
app.MapPut("/{key}", async (string key, HttpRequest request) =>
{
    using var data = new MemoryStream();
    await request.Body.CopyToAsync(data, request.HttpContext.RequestAborted);
    // An empty fixed-length body may finish without making trailers
    // available. SupportsTrailers alone only reports the feature.
    if (request.CheckTrailersAvailable() && request.GetTrailer("X-Note") == "end")
        request.HttpContext.Response.Headers["X-Observed-Note"] = "yes";
    var bytes = data.ToArray();
    if (items.TryAdd(key, bytes))
        return Results.StatusCode(201);
    items[key] = bytes;
    return Results.NoContent();
});
app.MapMethods("/{key}", ["GET", "HEAD"], (string key) =>
{
    var data = items[key];
    // Keep the validator fixed in size as the representation grows.
    var tag = new Microsoft.Net.Http.Headers.EntityTagHeaderValue($"\"{Convert.ToHexString(SHA256.HashData(data))}\"");
    return Results.Bytes(data, entityTag: tag);
});
await app.RunAsync();
