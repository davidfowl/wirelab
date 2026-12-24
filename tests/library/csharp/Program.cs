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
        _ => new HttpResponse(int.Parse(request.Path[1..]), new byte[] { 1 })
    };
    return ValueTask.FromResult(response);
});
