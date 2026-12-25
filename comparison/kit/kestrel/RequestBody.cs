using Microsoft.AspNetCore.Connections.Features;
using Microsoft.AspNetCore.Http.Features;

static class RequestBody
{
    public static async Task RunAsync(WebApplication app, string action)
    {
        if (action is not ("read" or "drain" or "stop"))
            throw new ArgumentOutOfRangeException(nameof(action));

        var closed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        app.MapPost("/", async (HttpContext context) =>
        {
            // A complete POST may still have a successor on this connection.
            context.Features.GetRequiredFeature<IConnectionCompleteFeature>().OnCompleted(static state =>
            {
                ((TaskCompletionSource)state).TrySetResult();
                return Task.CompletedTask;
            }, closed);

            var body = context.Request.Body;
            context.Response.ContentLength = 0;
            await Console.Out.WriteLineAsync("head");
            // The first read lets Kestrel send 100 Continue if requested.
            var bytes = new byte[2];
            await body.ReadExactlyAsync(bytes.AsMemory(0, 1));
            if (bytes[0] != 'a')
                throw new InvalidDataException();
            await Console.Out.WriteLineAsync("first");

            if (action == "stop")
            {
                context.Response.Headers.Connection = "close";
                await Console.Out.WriteLineAsync("partial");
                return;
            }
            if (action == "read")
            {
                await body.ReadExactlyAsync(bytes);
                if (!bytes.AsSpan().SequenceEqual("bc"u8) || await body.ReadAsync(bytes) != 0)
                    throw new InvalidDataException();
            }
            else
            {
                await body.CopyToAsync(Stream.Null);
            }

            // RFC 9112 §7.1 requires the trailer section to end before reuse.
            var trailers = context.Features.Get<IHttpRequestTrailersFeature>();
            int count = trailers is { Available: true } ? trailers.Trailers.Count : 0;
            await Console.Out.WriteLineAsync($"complete {count}");
        });
        app.MapGet("/next", async (HttpContext context) =>
        {
            await Console.Out.WriteLineAsync("next");
            context.Response.StatusCode = StatusCodes.Status204NoContent;
            context.Response.Headers.Connection = "close";
        });

        await app.StartAsync();
        await Console.Out.WriteLineAsync(new Uri(app.Urls.Single()).Port.ToString());
        await closed.Task;
        await app.StopAsync();
    }
}
