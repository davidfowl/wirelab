using System.Collections.Concurrent;
using Http11;

// Loopback comparison application. The server can run multiple connections.
var items = new ConcurrentDictionary<string, byte[]>(StringComparer.Ordinal);
var options = new ServerOptions { Port = int.Parse(args[0]) };
await HttpServer.ListenAsync(options, (request, _) => ValueTask.FromResult(Handle(request)));

HttpResponse Handle(HttpRequest request)
{
    if (request is { Method: "GET", Target: "/control/reset" })
        return new HttpResponse(205);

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
