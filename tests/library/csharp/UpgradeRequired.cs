#nullable enable
using Http11;

/// <summary>Host for tests/library/upgrade_required.py. Every path but /other returns a 426.</summary>
static class UpgradeRequired
{
    public static Task Listen(int port, string? protocol, bool streaming)
    {
        var options = new ServerOptions { Port = port, UpgradeProtocol = protocol };
        return streaming
            ? HttpServer.ListenAsync(options, (request, _, _) => ValueTask.FromResult(Reply(request)))
            : HttpServer.ListenAsync(options, (request, _) => ValueTask.FromResult(Reply(request)));
    }

    static HttpResponse Reply(HttpRequest request)
    {
        if (request.Path == "/other") return new HttpResponse(200, "abc"u8.ToArray());
        if (request.Path == "/hint")
            return HttpResponse.EarlyHints("</a.css>", _ => ValueTask.FromResult(Planned(new(426, "abc"u8.ToArray()))));
        if (request.Path == "/named")
            return new HttpResponse(426) { Headers = { new("Upgrade", "other") } };
        var response = request.Path switch
        {
            "/stream" => HttpResponse.Stream(Produce, null, 426),
            "/fixed" => HttpResponse.Stream(Produce, 3, 426),
            "/duplex" => HttpResponse.Duplex(async (input, output, _) =>
            {
                await input.DrainAsync();
                await output.WriteAsync("abc"u8.ToArray());
            }, 426),
            _ => new HttpResponse(426, "abc"u8.ToArray())
        };
        if (request.Path == "/tail") response.Trailers.Add(new("X-End", "yes"));
        if (request.Path.StartsWith("/count/", StringComparison.Ordinal))
            for (int left = int.Parse(request.Path[7..]); left > 0; left--) response.Headers.Add(new("X-Pad", "x"));
        else Planned(response);
        return response;
    }

    static HttpResponse Planned(HttpResponse response)
    {
        response.Headers.Add(new("X-Test", "planned"));
        return response;
    }

    static async ValueTask Produce(HttpResponseBody body, CancellationToken token)
    {
        await body.WriteAsync("a"u8.ToArray());
        await body.WriteAsync("bc"u8.ToArray());
    }
}
