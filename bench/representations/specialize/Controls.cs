using Http11;

var options = new ServerOptions { Port = int.Parse(args[0]), MaxBodyBytes = 8192, MaxBufferedBodyBytes = 8192 };
int size = int.Parse(Environment.GetEnvironmentVariable("TABLE") ?? "1");
string mode = Environment.GetEnvironmentVariable("MODE") ?? "paths";
var trace = HeaderProjection.Select("X-Trace");
if (mode == "paths")
{
    var selection = HeaderProjection.None;
    for (int i = 1; i < size; ++i) selection = selection.ForPath($"/cold{i}", trace);
    selection = selection.ForPath("/echo", trace);
    await HttpServer.ListenProjectedAsync(options, selection, Dispatch);
}
else
{
    int? local = mode == "both" ? 2 : null;
    int? shared = mode switch
    {
        "lookup" => null, "shared" or "both" => 4, _ => throw new ArgumentException(nameof(mode))
    };
    var routes = new List<Endpoint>();
    for (int i = 1; i < size; ++i)
        routes.Add(Endpoint.Buffered("POST", $"/cold{i}", trace, Echo, maxConcurrentRequests: local));
    routes.Add(Endpoint.Buffered("POST", "/echo", trace, Echo, maxConcurrentRequests: local));
    routes.Add(Endpoint.Buffered("GET", "/", HeaderProjection.None, Hello, maxConcurrentRequests: local));
    await new EndpointPlan(options, routes.ToArray(), shared).ListenAsync();
}

static ValueTask<HttpResponse> Dispatch(ProjectedRequest request, CancellationToken token) =>
    (request.Method, request.Path) switch
    {
        ("GET", "/") => Hello(request, token),
        ("POST", "/echo") => Echo(request, token),
        _ => new(new HttpResponse(404))
    };

static ValueTask<HttpResponse> Hello(ProjectedRequest request, CancellationToken token)
{
    return new(Replies.Hello);
}

static ValueTask<HttpResponse> Echo(ProjectedRequest request, CancellationToken token)
{
    int seen = 0;
    foreach (var value in request.Values("X-Trace"))
    {
        if (value != (seen == 0 ? "one" : "two")) return new(new HttpResponse(400));
        seen++;
    }
    if (seen != 2) return new(new HttpResponse(400));
    var response = new HttpResponse(200, request.Body);
    if (request.Trailers.Any(field => field is { Name: "x-note", Value: "end" }))
        response.Headers.Add(new("X-Observed-Note", "yes"));
    return new(response);
}

file static class Replies
{
    internal static readonly HttpResponse Hello = HttpResponse.Text("Hello World!");
}
