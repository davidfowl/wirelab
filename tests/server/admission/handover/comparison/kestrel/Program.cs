using System.Net;
using Microsoft.AspNetCore.Server.Kestrel.Core;

if (args is not [var portText, "0" or "8"] || !ushort.TryParse(portText, out var port) || port == 0)
    throw new ArgumentException("usage: Kestrel PORT 0|8");

var builder = WebApplication.CreateSlimBuilder();
builder.Logging.ClearProviders();
builder.WebHost.ConfigureKestrel(options =>
{
    if (args[1] == "8") options.Limits.MaxConcurrentConnections = 8;
    options.Listen(IPAddress.Loopback, port, endpoint => endpoint.Protocols = HttpProtocols.Http1);
});
var app = builder.Build();
var hello = Results.Bytes("Hello World!"u8.ToArray(), "text/plain; charset=utf-8");
app.MapGet("/", () => hello);
await app.RunAsync();
