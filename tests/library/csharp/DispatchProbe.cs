using Http11;

// Test fixture only. Stdin releases the wait without needing a functioning
// socket event loop. A failed HTTP probe cannot prevent the test from ending.
static class DispatchProbe
{
    public static async Task Run(int port, string mode)
    {
        if (mode is not ("sync" or "async" or "yield")) throw new ArgumentException(nameof(mode));
        var options = new ServerOptions { Port = port, MaxRequests = 2 };
        using var release = new SemaphoreSlim(0, 1);
        using var stop = new CancellationTokenSource();
        var listener = HttpServer.ListenAsync(options, Handle, stop.Token);
        if (listener.IsCompleted) await listener;
        Console.WriteLine("ready");
        if (Console.ReadLine() != "release") throw new InvalidDataException("Expected release");
        release.Release();
        if (Console.ReadLine() != "stop") throw new InvalidDataException("Expected stop");
        await stop.CancelAsync();
        try { await listener; }
        catch (OperationCanceledException) when (stop.IsCancellationRequested) { }

        async ValueTask Pause(CancellationToken token)
        {
            if (mode == "yield") await Task.Yield();
            Console.WriteLine($"entered {Environment.CurrentManagedThreadId} {Thread.CurrentThread.IsThreadPoolThread}");
            if (mode == "async") await release.WaitAsync(token);
            else release.Wait(token);
        }

        async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            switch (request.Path)
            {
                case "/handler":
                    await Pause(token);
                    return HttpResponse.Text("done");
                case "/producer":
                    return HttpResponse.Stream(async (body, cancellation) =>
                    {
                        await body.WriteAsync(1, span => { span[0] = (byte)'d'; return 1; });
                        await Pause(cancellation);
                        await body.WriteAsync(3, span => { "one"u8.CopyTo(span); return 3; });
                    }, 4);
                case "/probe":
                    return HttpResponse.Text("ok");
                default:
                    return new HttpResponse(404);
            }
        }
    }
}
