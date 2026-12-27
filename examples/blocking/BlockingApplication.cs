using Http11;

// The sample and load driver use the same handlers and dependency.
sealed class BlockingApplication(int capacity, bool startOnDemand) : IDisposable
{
    readonly BlockingWorkers workers = new(capacity, startOnDemand);
    readonly SemaphoreSlim entered = new(0);
    readonly ManualResetEventSlim released = new();

    public bool Released => released.IsSet;
    public int Started => workers.Started;

    // Stand in for a synchronous dependency. Only dedicated workers wait here.
    void Work(CancellationToken token)
    {
        entered.Release();
        released.Wait(token);
    }

    public async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
    {
        switch (request.Method, request.Path)
        {
            case ("GET", "/work"):
                var job = workers.TryRun(Work, token);
                if (job is null) return HttpResponse.Text("busy", 503);
                await job;
                return HttpResponse.Text("done");
            case ("GET", "/health"):
                return HttpResponse.Text("ok");
            case ("POST", "/release"):
                Release();
                return new HttpResponse(204);
            default:
                return new HttpResponse(404);
        }
    }

    public async Task WaitUntilFullAsync(CancellationToken token)
    {
        for (int i = 0; i < capacity; i++)
            await entered.WaitAsync(token);
    }

    public void Release() => released.Set();

    // Reset only after all requests in the previous batch have finished.
    public void Reset()
    {
        if (entered.CurrentCount != 0) throw new InvalidOperationException("Unexpected extra job");
        released.Reset();
    }

    // Drain the listener before disposing the application.
    public void Dispose()
    {
        workers.Dispose();
        released.Dispose();
        entered.Dispose();
    }
}
