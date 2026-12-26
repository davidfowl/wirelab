using System.Net;
using Http11;

if (args is not [var portText, "0" or "8"] || !ushort.TryParse(portText, out var port) || port == 0)
    throw new ArgumentException("usage: Hello PORT 0|8");

var options = new ServerOptions { Address = IPAddress.Loopback, Port = port };
if (args[1] == "8") options = options with { MaxConnections = 8 };

var hello = HttpResponse.Text("Hello World!");
var missing = new HttpResponse(404);
await HttpServer.ListenProjectedAsync(options, HeaderProjection.None, (request, _) =>
    ValueTask.FromResult(request is { Method: "GET", Path: "/" } ? hello : missing));
