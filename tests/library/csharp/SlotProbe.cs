using System.Collections.Concurrent;
using Http11;

static class SlotProbe
{
    // The original allocation schedule limits the heap in the child process.
    internal static Task Listen(int port, int workers)
    {
        long errors = 0;
        return HttpServer.ListenAsync(new ServerOptions
        {
            Port = port, MaxConnections = workers,
            ConnectionError = error =>
            {
                if (error is OutOfMemoryException) Interlocked.Increment(ref errors);
                throw new InvalidOperationException("reporter");
            }
        }, (request, _) => ValueTask.FromResult(HttpResponse.Text(
            request.Path == "/errors" ? $"{Interlocked.Read(ref errors)}" : $"{request.Body.Length}")));
    }

    // The driver inserts a fault only in a temporary copy of the library.
    // Keep the observed balance at callback time separate from the later GET.
    internal static Task Recovery(int port, int workers, bool throwing)
    {
        const int size = 3;
        var budget = new RequestBodyBudget(workers * size);
        var metrics = new ServerMetrics();
        var reports = new ConcurrentQueue<string>();
        return HttpServer.ListenAsync(new ServerOptions
        {
            Port = port, MaxConnections = workers, MaxBodyBytes = size,
            BodyBudget = budget, Metrics = metrics,
            ConnectionError = error =>
            {
                reports.Enqueue($"{error.GetType().Name}:{error.Message}:{budget.Available}");
                if (throwing) throw new InvalidOperationException("reporter");
            }
        }, (request, _) => ValueTask.FromResult(HttpResponse.Text(
            request.Path == "/state"
                ? $"{budget.Available} {metrics[ExchangeOutcome.TransportFailed]} {string.Join(',', reports)}"
                : $"{request.Body.Length}")));
    }
}
