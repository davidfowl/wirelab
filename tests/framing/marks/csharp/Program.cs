using System.Diagnostics;
using System.Text;
using Http11;

// Port. Each reply says when the handler ran, in ns on CLOCK_MONOTONIC, and
// repeats the method, the target and the body that it saw.
await HttpServer.ListenAsync(new ServerOptions { Port = int.Parse(args[0]) }, async (request, token) =>
{
    long at = Stopwatch.GetTimestamp();
    await Task.CompletedTask;
    return HttpResponse.Text($"{at} {request.Method} {request.Target} {Encoding.Latin1.GetString(request.Body.Span)}");
});
