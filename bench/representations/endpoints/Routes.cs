using Http11;

var options = new ServerOptions
{
    Port = int.Parse(args[0]), MaxBodyBytes = 8192, MaxBufferedBodyBytes = 8192
};
var plan = new EndpointPlan(options, [
    Endpoint.Buffered("GET", "/", HeaderProjection.None, Hello, maxBodyBytes: 0),
    Endpoint.Buffered("POST", "/echo", HeaderProjection.Select("X-Trace"), Echo, maxBodyBytes: 4096),
    Endpoint.Streaming("POST", "/upload", HeaderProjection.None, Upload,
                       maxBodyBytes: 6144, maxConcurrentRequests: 1)
], maxConcurrentRequests: 4);
await plan.ListenAsync();

static ValueTask<HttpResponse> Hello(ProjectedRequest request, CancellationToken token) =>
    ValueTask.FromResult(Replies.Hello);

static ValueTask<HttpResponse> Echo(ProjectedRequest request, CancellationToken token)
{
    int seen = 0;
    foreach (var value in request.Values("X-Trace"))
    {
        if (value != (seen == 0 ? "one" : "two")) return ValueTask.FromResult(new HttpResponse(400));
        seen++;
    }
    if (seen != 2) return ValueTask.FromResult(new HttpResponse(400));
    var response = new HttpResponse(200, request.Body);
    if (request.Trailers.Any(field => field is { Name: "x-note", Value: "end" }))
        response.Headers.Add(new("X-Observed-Note", "yes"));
    return ValueTask.FromResult(response);
}

static async ValueTask<HttpResponse> Upload(ProjectedRequest request, HttpRequestBody body, CancellationToken token)
{
    await body.DrainAsync();
    return new HttpResponse(204);
}

file static class Replies
{
    internal static readonly HttpResponse Hello = HttpResponse.Text("Hello World!");
}
