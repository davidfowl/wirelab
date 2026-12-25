using Http11;

// Run with a small heap limit. Uploads then fail to allocate.
static class SlotProbe
{
    internal static async Task Listen(int port, int workers)
    {
        long errors = 0;
        await HttpServer.ListenAsync(new ServerOptions
        {
            Port = port, MaxConnections = workers,
            // Reporting must not cost a slot either.
            ConnectionError = _ => { Interlocked.Increment(ref errors); throw new InvalidOperationException("reporter"); }
        }, async (request, token) =>
        {
            await Task.CompletedTask;
            return HttpResponse.Text(request.Path == "/errors" ? $"{Interlocked.Read(ref errors)}" : $"{request.Body.Length}");
        });
    }
}
