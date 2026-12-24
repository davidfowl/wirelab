using Http11;

if (args is ["client"])
{
    await ClientChecks.Check();
    await ClientUploadChecks.Check();
    return;
}

if (args is ["write-lifetime"])
{
    await WriteLifetime.Check();
    return;
}

if (args is ["body-lifetime"])
{
    BodyLifetime.Check();
    return;
}

if (args is ["async-response"])
{
    await AsyncResponseChecks.Check();
    return;
}

if (args is ["response-writer"])
{
    await ResponseWriterChecks.Check();
    return;
}

var options = new ServerOptions { Port = int.Parse(args[0]), MaxRequests = 2, MaxBodyBytes = 3, MaxBufferedBodyBytes = 4 };
var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
await HttpServer.ListenAsync(options, (request, _) =>
{
    if (request.Path == "/release")
    {
        release.TrySetResult();
        return ValueTask.FromResult(new HttpResponse(200));
    }
    var response = request.Path switch
    {
        var path when path.StartsWith("/tails/", StringComparison.Ordinal) => Tails(request),
        var path when path.StartsWith("/name/", StringComparison.Ordinal) =>
            new HttpResponse(200) { Headers = { new(path[6..], "x") } },
        var path when path.StartsWith("/pair/", StringComparison.Ordinal) && path.Length == 15 =>
            new HttpResponse(200) { Headers = { new(new string('N', int.Parse(path[6..10])),
                                                   new string('v', int.Parse(path[11..]))) } },
        var path when path.StartsWith("/budget/", StringComparison.Ordinal) => Budget(request),
        "/hold" => HttpResponse.Stream(async (body, token) =>
        {
            await body.WriteAsync(request.Body[..1]);
            await release.Task.WaitAsync(token);
            await body.WriteAsync(request.Body[1..]);
        }, request.Body.Length),
        "/stream" or "/stream/fail" or "/stream/fixed" => HttpResponse.Stream(async (body, token) =>
        {
            await body.WriteAsync(1, span => { span[0] = (byte)'a'; return 1; });
            await Task.Yield();
            token.ThrowIfCancellationRequested();
            if (request.Path == "/stream/fail") throw new IOException("Stopped after the first write");
            await body.WriteAsync(2, span => { "\r\n"u8.CopyTo(span); return 2; });
        }, request.Path == "/stream/fixed" ? 3 : null),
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

static HttpResponse Budget(HttpRequest request)
{
    int status = int.Parse(request.Path[8..]);
    var response = new HttpResponse(status, status == 200 ? "0123456789"u8.ToArray() : ReadOnlyMemory<byte>.Empty);
    foreach (var (name, value) in request.Headers)
    {
        if (!int.TryParse(value, out int n) || n < 0) continue;
        if (name == "x-count" && n <= 101)
            for (int i = 0; i < n; i++) response.Headers.Add(new("X-Pad", "x"));
        if (name == "x-pad" && n <= 8193)
            response.Headers.Add(new("X-Pad", new string('x', n)));
    }
    return response;
}

static HttpResponse Planned(string path)
{
    bool empty = path.StartsWith("/empty/", StringComparison.Ordinal);
    int status = int.Parse(empty ? path[7..] : path[1..]);
    return new HttpResponse(status, empty ? ReadOnlyMemory<byte>.Empty : "abc"u8.ToArray())
    {
        Headers = { new("X-Test", "planned") }
    };
}

static HttpResponse Tails(HttpRequest request)
{
    var response = new HttpResponse(int.Parse(request.Path[7..]));
    foreach (var (name, value) in request.Headers)
    {
        int.TryParse(value, out int n);
        switch (name)
        {
            case "x-body" when n is >= 0 and <= 65536:
                response = response with { Body = Enumerable.Repeat((byte)'b', n).ToArray() };
                break;
            case "x-headers" when n <= 101:
            case "x-tails" when n <= 101:
                var fields = name == "x-tails" ? response.Trailers : response.Headers;
                for (int i = 0; i < n; i++) fields.Add(new("X-Pad", "x"));
                break;
            case "x-width" when n is >= 0 and <= 8193:
                response.Trailers.Add(new("X-Pad", new string('x', n)));
                break;
            case "x-long" when n is >= 0 and <= 8193:
                response.Trailers.Add(new("X-" + new string('n', n), ""));
                break;
            case "x-char" when n is >= 0 and <= 255:
                response.Trailers.Add(new($"X-A{(char)n}B", "end"));
                break;
            case "x-invalid": response.Trailers.Add(new("X-Note", "a\r\nb")); break;
            case "x-field": response.Trailers.Add(new(value, "end")); break;
        }
    }
    return response;
}
