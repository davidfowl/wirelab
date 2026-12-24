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
        Task outstanding = null;
        using var stop = new CancellationTokenSource();
        var listener = HttpServer.ListenGracefullyAsync(options, Handle, stop.Token);
        if (listener.IsCompleted) await listener;
        Console.WriteLine("ready");
        Expect("stop");
        var write = Volatile.Read(ref outstanding);
        if (write is { IsCompleted: true }) throw new InvalidOperationException("Expected pending socket write");
        stop.Cancel();
        if (write is { IsCompleted: true }) throw new InvalidOperationException("Stop interrupted pending write");
        Console.WriteLine("draining");
        switch (Console.ReadLine())
        {
            case "release": release.SetResult(); break;
            case "wait": break;
            default: throw new InvalidDataException("Expected release or wait");
        }
        var result = await listener;
        if (write != null)
        {
            try { await write; }
            catch (OperationCanceledException) when (result == ShutdownResult.TimedOut) { }
            if (write.IsCanceled != (result == ShutdownResult.TimedOut))
                throw new InvalidOperationException("Unexpected transport completion");
        }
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

        async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            switch (request.Path)
            {
                case "/held":
                    Console.WriteLine("entered");
                    await release.Task.WaitAsync(token);
                    return HttpResponse.Text("done");
                case "/write":
                    const int length = 16 * 1024 * 1024;
                    return HttpResponse.Stream(async (body, _) =>
                    {
                        var pending = body.WriteAsync(length, span =>
                        {
                            span.Fill((byte)'w');
                            return span.Length;
                        }).AsTask();
                        Volatile.Write(ref outstanding, pending);
                        Console.WriteLine("writing");
                        await pending;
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
