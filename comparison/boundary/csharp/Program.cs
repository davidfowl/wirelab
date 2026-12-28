#nullable enable
using System.Collections.Concurrent;
using Http11;

// Loopback comparison application. The server can run multiple connections.
var items = new ConcurrentDictionary<string, byte[]>(StringComparer.Ordinal);
var options = new ServerOptions { Port = int.Parse(args[0]) };
// The connection benchmark asks for more slots than the default.
if (args.Length > 1) options = new ServerOptions { Port = int.Parse(args[0]), MaxConnections = int.Parse(args[1]) };
// With a folder, content is kept in one file there, opened for each GET as nginx does.
string? file = args.Length > 2 ? Path.Combine(args[2], "stored-body") : null;
await HttpServer.ListenAsync(options, (request, _) => ValueTask.FromResult(file == null ? Handle(request) : InFile(request, file)));

static HttpResponse InFile(HttpRequest request, string file)
{
    if (request.Target != "/stored-body") return new HttpResponse(404);
    if (request.Method == "PUT")
    {
        File.WriteAllBytes(file, request.Body.Span);
        return new HttpResponse(201);
    }
    var handle = File.OpenHandle(file, share: FileShare.ReadWrite | FileShare.Delete);
    return HttpResponse.File(handle, 0, checked((int)RandomAccess.GetLength(handle)));
}

// Stateless control routes must do the same work without touching storage in
// every implementation. The benchmark times GET /control/links (#322).
HttpResponse Handle(HttpRequest request) => Control(request) ?? Stored(request);

static HttpResponse? Control(HttpRequest request)
{
    if (request is { Method: "GET", Target: "/control/tails/names" })
        return new HttpResponse(200, "abc"u8.ToArray())
        {
            Trailers = { new("X-Zone", "west"), new("X-Note", "red, blue"), new("x-zone", "east") }
        };

    if (request is { Method: "GET", Target: "/control/tails/body" or "/control/tails/empty" })
    {
        var response = new HttpResponse(200, request.Target.EndsWith("/body", StringComparison.Ordinal)
            ? "abc"u8.ToArray() : ReadOnlyMemory<byte>.Empty);
        response.Headers.Add(new("X-Note", "start"));
        response.Trailers.Add(new("X-Note", "end"));
        return response;
    }

    if (request is { Method: "GET" or "HEAD", Target: "/control/links" })
    {
        var response = HttpResponse.Write(3, static destination =>
        {
            "abc"u8.CopyTo(destination);
            return 3;
        });
        response.Headers.Add(new("X-Label", "  red:blue  "));
        response.Headers.Add(new("Link", "</a>; rel=first; title=\"a,b\""));
        response.Headers.Add(new("Link", "</b>; rel=last; title=\"c:d\""));
        return response;
    }

    if (request is { Method: "GET", Target: "/control/reset" })
        return new HttpResponse(205);

    return null;
}

HttpResponse Stored(HttpRequest request)
{
    if (request.Method == "PUT")
    {
        var data = request.Body.ToArray();
        var created = items.TryAdd(request.Target, data);
        if (!created)
            items[request.Target] = data;

        var response = new HttpResponse(created ? 201 : 204);
        if (request.Trailers.Any(field => field is { Name: "x-note", Value: "end" }))
            response.Headers.Add(new("X-Observed-Note", "yes"));
        return response;
    }

    if (request.Method is "GET" or "HEAD")
    {
        if (!items.TryGetValue(request.Target, out var data))
            return new HttpResponse(404);
        // The comparison sends one literal wildcard for an existing key.
        return request.Headers.Any(field => field is { Name: "if-none-match", Value: "*" })
            ? new HttpResponse(304)
            : new HttpResponse(200, data);
    }

    return new HttpResponse(501);
}
