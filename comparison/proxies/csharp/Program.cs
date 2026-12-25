using System.Text;
using Http11;

// Port. Records each request the handler gets. GET /log returns and clears it.
// "own" says that the request lacks the field every proxy here adds.
var log = new StringBuilder();
var options = new ServerOptions { Port = int.Parse(args[0]), MaxConnections = 64 };
await HttpServer.ListenAsync(options, async (request, token) =>
{
    await Task.CompletedTask;
    if (request.Path == "/log")
        lock (log)
        {
            string text = log.ToString();
            log.Clear();
            return HttpResponse.Text(text);
        }
    uint sum = 0;
    foreach (byte b in request.Body.Span) sum = sum * 31 + b;
    string note = request.Trailers.FirstOrDefault(field => field.Name == "x-note").Value ?? "-";
    int marks = request.Headers.Count(field => field.Name == "x-proxied");
    string line = $"{request.Method} {request.Target} {request.Body.Length} {sum} {note}";
    lock (log) log.Append(line).Append(marks == 1 ? " proxied\n" : " own\n");
    if (request.Path == "/none") return new HttpResponse(204);
    if (request.Path == "/large") return HttpResponse.Text(new string('l', 300000));
    if (request.Path == "/stream")
        return HttpResponse.Stream(async (body, _) =>
        {
            for (int i = 0; i < 30; i++) await body.WriteAsync(10000, span => { span.Fill((byte)'s'); return span.Length; });
        });
    return HttpResponse.Text(line);
});
