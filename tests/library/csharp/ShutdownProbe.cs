using System.Collections.Concurrent;
using Http11;

// Test-only host control. The release path must still work after accept stops.
static class ShutdownProbe
{
    public static async Task Run(int port, int milliseconds)
    {
        var options = new ServerOptions
        {
            Port = port, MaxConnections = 3,
            ShutdownTimeout = TimeSpan.FromMilliseconds(milliseconds)
        };
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        int successors = 0;
        var outstanding = new ConcurrentQueue<(Task Transport, Task Report)>();
        using var stop = new CancellationTokenSource();
        var listener = HttpServer.ListenGracefullyAsync(options, Handle, stop.Token);
        if (listener.IsCompleted) await listener;
        Console.WriteLine("ready");
        Expect("stop");
        var writes = outstanding.ToArray();
        if (writes.Any(write => write.Transport.IsCompleted)) throw new InvalidOperationException("Expected pending socket write");
        stop.Cancel();
        if (writes.Any(write => write.Transport.IsCompleted)) throw new InvalidOperationException("Stop interrupted pending write");
        Console.WriteLine("draining");
        switch (Console.ReadLine())
        {
            case "release": release.SetResult(); break;
            case "wait": break;
            default: throw new InvalidDataException("Expected release or wait");
        }
        var result = await listener;
        bool interrupted = false;
        foreach (var write in writes)
        {
            try { await write.Report; }
            catch (OperationCanceledException) { interrupted = true; }
        }
        if (writes.Length != outstanding.Count ||
            writes.Length > 0 && interrupted != (result == ShutdownResult.TimedOut))
            throw new InvalidOperationException("Unexpected transport completion");
        Console.WriteLine($"stopped {result} {Volatile.Read(ref successors)}");

        // Bind the same endpoint in the same process, with a new application.
        Expect("restart");
        using var again = new CancellationTokenSource();
        var restarted = HttpServer.ListenGracefullyAsync(options,
            static (_, _) => ValueTask.FromResult(HttpResponse.Text("new")), again.Token);
        if (restarted.IsCompleted) await restarted;
        Console.WriteLine("ready");
        Expect("stop");
        again.Cancel();
        Console.WriteLine($"stopped {await restarted} {Volatile.Read(ref successors)}");

        static void Expect(string command)
        {
            if (Console.ReadLine() != command) throw new InvalidDataException($"Expected {command}");
        }

        // A cancelled listener may finish before the producer continuation
        // runs. Join its report as well as checking the raw transport task.
        static async Task ReportAsync(Task pending, char id)
        {
            try { await pending; }
            finally
            {
                if (id != 'w')
                    Console.WriteLine($"{(pending.IsCompletedSuccessfully ? "written" : "interrupted")} {id}");
            }
        }

        async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            switch (request.Path)
            {
                case "/held":
                    Console.WriteLine("entered");
                    await release.Task.WaitAsync(token);
                    return HttpResponse.Text("done");
                case "/write":
                case "/write/1":
                case "/write/2":
                case "/write/3":
                    char id = request.Path == "/write" ? 'w' : request.Path[^1];
                    const int length = 16 * 1024 * 1024;
                    return HttpResponse.Stream(async (body, _) =>
                    {
                        var pending = body.WriteAsync(length, span =>
                        {
                            span.Fill((byte)id);
                            return span.Length;
                        }).AsTask();
                        var report = ReportAsync(pending, id);
                        outstanding.Enqueue((pending, report));
                        Console.WriteLine("writing");
                        await report;
                    }, length);
                case "/stream":
                    return HttpResponse.Stream(async (body, cancellation) =>
                    {
                        await body.WriteAsync(1, span => { span[0] = (byte)'d'; return 1; });
                        await release.Task.WaitAsync(cancellation);
                        await body.WriteAsync(3, span => { "one"u8.CopyTo(span); return 3; });
                    });
                case "/echo": return new HttpResponse(200, request.Body);
                case "/probe": return HttpResponse.Text("ok");
                default:
                    Interlocked.Increment(ref successors);
                    return new HttpResponse(404);
            }
        }
    }
}
