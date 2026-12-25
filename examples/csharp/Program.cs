using Http11;
using System.Net.Sockets;

var options = new ServerOptions
{
    Port = args.Length == 0 ? 8080 : int.Parse(args[0]),
    MaxConnectionsPerAddress = args.Length < 2 ? 0 : int.Parse(args[1])
};

try
{
    await HttpServer.ListenAsync(options, Handle);
}
catch (SocketException error) when (error.SocketErrorCode == SocketError.AddressAlreadyInUse)
{
    Console.Error.WriteLine($"Port {options.Port} is already in use.");
    Environment.ExitCode = 1;
}

static ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken cancellation)
{
    var response = (request.Method, request.Path) switch
    {
        ("GET" or "HEAD", "/") => HttpResponse.Text("Hello World!"),
        ("POST", "/echo") => Echo(request),
        _ => HttpResponse.Text("Not found", 404)
    };
    return ValueTask.FromResult(response);
}

static HttpResponse Echo(HttpRequest request)
{
    var response = new HttpResponse(200, request.Body);
    // RFC 9110 §6.5.1. Inspect trailers separately from initial headers.
    if (request.Trailers.Any(field => field is { Name: "x-note", Value: "end" }))
        response.Headers.Add(new("X-Observed-Note", "yes"));
    return response;
}
