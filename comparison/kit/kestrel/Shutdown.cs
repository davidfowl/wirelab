using System.Collections.Concurrent;
using System.Net;
using Microsoft.AspNetCore.Connections.Features;
using Microsoft.AspNetCore.Http.Features;
using Microsoft.AspNetCore.Server.Kestrel.Core;

// The control pipe and deadlines belong to the conformance fixture.
// Kestrel owns admission, draining, response framing and connection closure.
static class Shutdown
{
    public static async Task RunAsync(WebApplication app, string[] args)
    {
        var grace = TimeSpan.FromMilliseconds(int.Parse(args[1]));
        var body = args.Length == 3 ? TimeSpan.FromMilliseconds(int.Parse(args[2])) : Timeout.InfiniteTimeSpan;
        await Generation(app, grace, body, restart: false);

        Expect("restart");
        var builder = WebApplication.CreateSlimBuilder();
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(options =>
        {
            options.Limits.MaxConcurrentConnections = 3;
            options.Listen(IPAddress.Loopback, int.Parse(args[0]), endpoint => endpoint.Protocols = HttpProtocols.Http1);
        });
        await Generation(builder.Build(), grace, body, restart: true);
    }

    static void Expect(string word)
    {
        if (Console.ReadLine() != word) throw new InvalidDataException($"Expected {word}");
    }

    static async Task Generation(WebApplication app, TimeSpan grace, TimeSpan body, bool restart)
    {
        await using var host = app;
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var draining = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var writes = new ConcurrentBag<Task>();
        int successors = 0, pending = 0;
        bool? writeCompleted = null;
        app.Run(async context =>
        {
            var lifetime = context.Features.GetRequiredFeature<IConnectionLifetimeNotificationFeature>();
            using var notice = lifetime.ConnectionClosedRequested.Register(() => draining.TrySetResult());
            var response = context.Response;
            var aborted = context.RequestAborted;
            string path = context.Request.Path.Value;
            switch (path)
            {
                case "/probe":
                    await Fixed(response, restart ? "new" : "ok");
                    break;
                case "/next":
                    Interlocked.Increment(ref successors);
                    break;
                case "/held":
                    Console.WriteLine("entered");
                    await release.Task.WaitAsync(aborted);
                    await Fixed(response, "done");
                    break;
                case "/stream":
                    await response.WriteAsync("d");
                    await release.Task.WaitAsync(aborted);
                    await response.WriteAsync("one");
                    break;
                case "/echo":
                    var data = new byte[4];
                    await context.Request.Body.ReadExactlyAsync(data, aborted);
                    response.ContentLength = data.Length;
                    await response.Body.WriteAsync(data, aborted);
                    break;
                case "/pull":
                    await Pull(context, body);
                    await Fixed(response, "done");
                    break;
                case "/write" or "/write/1" or "/write/2" or "/write/3":
                    var id = path == "/write" ? 'w' : path[^1];
                    var bytes = new byte[16 * 1024 * 1024];
                    bytes.AsSpan().Fill((byte)id);
                    response.ContentLength = bytes.Length;
                    Interlocked.Increment(ref pending);
                    bool completed = false;
                    try
                    {
                        var write = response.Body.WriteAsync(bytes.AsMemory(), aborted).AsTask();
                        writes.Add(write);
                        Console.WriteLine("writing");
                        await write;
                        completed = !aborted.IsCancellationRequested;
                    }
                    catch (Exception e) when (e is IOException or OperationCanceledException) { }
                    finally
                    {
                        Interlocked.Decrement(ref pending);
                        if (id == 'w') writeCompleted = completed;
                        else Console.WriteLine(completed ? $"written {id}" : $"interrupted {id}");
                    }
                    break;
                default:
                    response.StatusCode = 404;
                    break;
            }
        });

        await app.StartAsync();
        Console.WriteLine("ready");
        Expect("stop");
        if (writes.Any(write => write.IsCompleted))
            throw new InvalidOperationException("Write completed before stop");

        using var deadline = new CancellationTokenSource(grace);
        var stopping = app.StopAsync(deadline.Token);
        if (!restart)
        {
            // Kestrel requests graceful connection closure after unbinding.
            // Empty generations have no connection to notify.
            await Task.WhenAny(draining.Task, stopping);
            Console.WriteLine("draining");
            switch (Console.ReadLine())
            {
                case "release": release.SetResult(); break;
                case "wait": break;
                default: throw new InvalidDataException("Expected release or wait");
            }
        }
        await stopping;
        bool expired = deadline.IsCancellationRequested;
        if (Volatile.Read(ref pending) != 0)
            throw new InvalidOperationException("Write still pending at stop");
        // A single write can succeed even when another connection keeps the
        // host alive until grace expires. Preserve both facts. The extra field
        // deliberately fails the strict stop check and lets the observer read
        // the paused peer after shutdown instead of losing it to a fixture exit.
        string mismatch = writeCompleted == expired
            ? (expired ? " write=completed" : " write=interrupted") : "";
        Console.WriteLine($"stopped {(expired ? "TimedOut" : "Drained")} {successors}{mismatch}");
    }

    static Task Fixed(HttpResponse response, string ascii)
    {
        response.ContentLength = ascii.Length;
        return response.WriteAsync(ascii);
    }

    static async Task Pull(HttpContext context, TimeSpan budget)
    {
        // Kestrel's minimum data rate is different from the fixture's absolute
        // body deadline. Apply that policy to this request only, from entry.
        using var deadline = new CancellationTokenSource(budget);
        using var registration = deadline.Token.Register(context.Abort);
        var input = context.Request.Body;
        var first = new byte[1];
        try
        {
            await input.ReadExactlyAsync(first);
            if (first[0] != 'd') throw new InvalidDataException("Expected d");
            Console.WriteLine("reading");
            if (context.Request.ContentLength is not null)
            {
                var rest = new byte[3];
                await input.ReadExactlyAsync(rest);
                if (!rest.AsSpan().SequenceEqual("one"u8)) throw new InvalidDataException("Expected one");
            }
            await input.CopyToAsync(Stream.Null);
            var trailers = context.Features.Get<IHttpRequestTrailersFeature>();
            int count = trailers is { Available: true } ? trailers.Trailers.Count : 0;
            Console.WriteLine($"complete {count}");
        }
        catch (Exception e) when (e is IOException or OperationCanceledException)
        {
            try
            {
                _ = await input.ReadAsync(first);
                throw new InvalidDataException("A failed read succeeded on retry");
            }
            catch (Exception retry) when (retry is IOException or OperationCanceledException)
            {
                Console.WriteLine("failed");
            }
        }
    }
}
