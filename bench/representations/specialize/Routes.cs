using Http11;

var options = new ServerOptions
{
    Port = int.Parse(args[0]), MaxBodyBytes = 8192, MaxBufferedBodyBytes = 8192
};
var plan = new EndpointPlan(options, [
    Endpoint.FixedText("GET", "/", "Hello World!", maxBodyBytes: 0),
    Endpoint.Borrowed("POST", "/echo", EndpointField.Many("X-Trace"), Echo, maxBodyBytes: 4096),
    Endpoint.Borrowed("POST", "/single", EndpointField.Required("X-Trace"), Single, maxBodyBytes: 4096),
    Endpoint.Borrowed("POST", "/optional", EndpointField.Optional("X-Trace"), Single, maxBodyBytes: 4096),
    Endpoint.Streaming("POST", "/upload", HeaderProjection.None, Upload,
                       maxBodyBytes: 6144, maxConcurrentRequests: 1)
], maxConcurrentRequests: 4);
await plan.ListenAsync();

static BorrowedReply Echo(BorrowedRequest request)
{
    if (request.SelectedHeaders is not [{ Value: "one" }, { Value: "two" }])
        return new HttpResponse(400);
    return EchoWithNote(request);
}

static BorrowedReply Single(BorrowedRequest request) =>
    request.TryGetRawQuery(out var query) && query.SequenceEqual("note=yes")
        ? EchoWithNote(request) : request.Echo();

static BorrowedReply EchoWithNote(BorrowedRequest request) =>
    request.Trailers.Contains(new HttpField("x-note", "end"))
        ? request.Echo(new HttpField("X-Observed-Note", "yes")) : request.Echo();

static async ValueTask<HttpResponse> Upload(ProjectedRequest request, HttpRequestBody body, CancellationToken token)
{
    await body.DrainAsync();
    return new HttpResponse(204);
}
