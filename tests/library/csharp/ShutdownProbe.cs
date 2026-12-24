using System.Collections.Concurrent;
using Http11;

// Test-only host control. The release path must still work after accept stops.
static class ShutdownProbe
{
    public static async Task Run(int port, int milliseconds, int? bodyMs)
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
        var reads = new ConcurrentQueue<Task<HttpResponse>>();
        var listener = bodyMs is int budget
            ? HttpServer.ListenGracefullyAsync(options with { BodyTimeout = TimeSpan.FromMilliseconds(budget) }, Pull, stop.Token)
            : HttpServer.ListenGracefullyAsync(options, Handle, stop.Token);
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
        // A cancelled listener joins outstanding input I/O. The application
        // continuation can still be about to report the result.
        foreach (var read in reads) await read;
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

        ValueTask<HttpResponse> Pull(HttpRequest request, HttpRequestBody body, CancellationToken token)
        {
            if (request.Path != "/pull") return Handle(request, token);
            var read = ReadAsync(body, token);
            reads.Enqueue(read);
            return new(read);
        }

        static async Task<HttpResponse> ReadAsync(HttpRequestBody body, CancellationToken token)
        {
            byte[] data = new byte[4];
            if (await body.ReadAsync(data.AsMemory(0, 1)) != 1 || data[0] != 'd' || body.IsComplete)
                throw new InvalidDataException("Missing first byte");
            Console.WriteLine("reading");
            try
            {
                if (body.ContentLength.HasValue)
                {
                    int offset = 1;
                    while (offset < data.Length)
                    {
                        int n = await body.ReadAsync(data.AsMemory(offset));
                        if (n == 0) throw new EndOfStreamException();
                        offset += n;
                    }
                    if (!data.AsSpan().SequenceEqual("done"u8)) throw new InvalidDataException();
                }
                else await body.DrainAsync();
                Console.WriteLine($"complete {body.Trailers.Count}");
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested)
            {
                if (body.IsComplete) throw new InvalidDataException("Cancelled read reached end");
                try
                {
                    await body.DrainAsync();
                    throw new InvalidOperationException("Retry succeeded");
                }
                catch (Exception e) when (e is ObjectDisposedException or IOException) { }
                Console.WriteLine("failed");
            }
            // Try to return success even if the application caught cancellation.
            return HttpResponse.Text("done");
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
