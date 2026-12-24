using System.Buffers.Binary;
using System.Net;
using Microsoft.AspNetCore.Server.Kestrel.Core;

int port = int.Parse(args[1]);
bool links = args[2] == "3";
var target = links ? "/control/links" : "/stored-body";
var payload = links ? "abc"u8.ToArray() : new byte[65536];
if (!links)
    for (int i = 0; i < payload.Length; i++) payload[i] = (byte)i;
const string Label = "  red:blue  ";
const string First = "</a>; rel=first; title=\"a,b\"";
const string Second = "</b>; rel=last; title=\"c:d\"";

// Both paths check the route directly and return one precomputed array.
if (args[0] == "Kestrel")
{
    var builder = WebApplication.CreateSlimBuilder();
    builder.Logging.ClearProviders();
    builder.WebHost.ConfigureKestrel(options =>
    {
        options.AddServerHeader = false;
        options.Listen(IPAddress.Loopback, port, endpoint => endpoint.Protocols = HttpProtocols.Http1);
    });
    var app = builder.Build();
    app.Run(context =>
    {
        var response = context.Response;
        if (context.Request.Method != "GET" || context.Request.Path.Value != target)
        {
            response.StatusCode = 404;
            return Task.CompletedTask;
        }
        if (links)
        {
            response.Headers.Append("X-Label", Label);
            response.Headers.Append("Link", First);
            response.Headers.Append("Link", Second);
        }
        response.ContentLength = payload.Length;
        return response.Body.WriteAsync(payload, 0, payload.Length);
    });
    app.StartAsync().GetAwaiter().GetResult();
}
else if (args[0] == "C#")
{
    var listener = Http11.HttpServer.ListenAsync(new() { Port = port }, (request, _) =>
    {
        if (request.Method != "GET" || request.Path != target)
            return ValueTask.FromResult(new Http11.HttpResponse(404));
        var response = new Http11.HttpResponse(200, payload);
        if (links)
        {
            response.Headers.Add(new("X-Label", Label));
            response.Headers.Add(new("Link", First));
            response.Headers.Add(new("Link", Second));
        }
        return ValueTask.FromResult(response);
    });
    if (listener.IsCompleted) listener.GetAwaiter().GetResult();
}
else throw new ArgumentException("Expected C# or Kestrel");

// Out-of-band samples on the main thread. No metric code in either handler.
using var input = Console.OpenStandardInput();
using var output = Console.OpenStandardOutput();
Span<byte> sample = stackalloc byte[sizeof(long)];
while (input.ReadByte() == '?')
{
    BinaryPrimitives.WriteInt64LittleEndian(sample, GC.GetTotalAllocatedBytes(precise: true));
    output.Write(sample);
    output.Flush();
}
