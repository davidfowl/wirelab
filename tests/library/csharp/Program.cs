using Http11;

var options = new ServerOptions { Port = int.Parse(args[0]), MaxRequests = 2, MaxBodyBytes = 3 };
await HttpServer.ListenAsync(options, (request, _) =>
{
    var response = request.Path switch
    {
        "/length" => new HttpResponse(200) { Headers = { new("CoNtEnT-LeNgTh", "3") } },
        "/coding" => new HttpResponse(200) { Headers = { new("Transfer-Encoding", "chunked") } },
        "/newline" => new HttpResponse(200) { Headers = { new("X-Test", "a\r\nb") } },
        "/throw" => throw new InvalidOperationException(),
        "/reset" => new HttpResponse(205),
        "/ok" => new HttpResponse(200, request.Body) { Headers = { new("X-Test", "yes") } },
        _ => Planned(request.Path)
    };
    return ValueTask.FromResult(response);
});

static HttpResponse Planned(string path)
{
    bool empty = path.StartsWith("/empty/", StringComparison.Ordinal);
    int status = int.Parse(empty ? path[7..] : path[1..]);
    return new HttpResponse(status, empty ? ReadOnlyMemory<byte>.Empty : "abc"u8.ToArray())
    {
        Headers = { new("X-Test", "planned") }
    };
}
