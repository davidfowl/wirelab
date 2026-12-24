using Http11;

var options = new ServerOptions { Port = args.Length == 0 ? 8080 : int.Parse(args[0]) };

await HttpServer.ListenAsync(options, (request, cancellation) =>
{
    var response = (request.Method, request.Path) switch
    {
        ("GET" or "HEAD", "/") => HttpResponse.Text("Hello World!"),
        ("POST", "/echo") => Echo(request),
        _ => HttpResponse.Text("Not found", 404)
    };
    return ValueTask.FromResult(response);
});

static HttpResponse Echo(HttpRequest request)
{
    var response = new HttpResponse(200, request.Body);
    // RFC 9110 §6.5.1. Inspect trailers separately from initial headers.
    if (request.Trailers.Any(field => field is { Name: "x-note", Value: "end" }))
        response.Headers.Add(new("X-Observed-Note", "yes"));
    return response;
}
