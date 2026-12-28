using Http11;
using System.Net;

var options = new ServerOptions
{
    Address = IPAddress.Loopback,
    Port = int.Parse(args.Single()),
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

await HttpServer.ListenAsync(options, (request, _) =>
    ValueTask.FromResult((request.Method, request.Path) switch
    {
        ("GET", "/pieces/large") => large,
        ("GET" or "POST", "/ok") => ok,
        _ => new HttpResponse(404)
    }));
