using System.Text;
using Http11;

// Port, then how long a connection may wait for its next request in ms. Records each request the handler gets. GET /log returns and clears it.
// "own" says that the request lacks the field every proxy here adds.
// Our own proxies add an address that no client has.
var log = new StringBuilder();
var options = new ServerOptions {
    Port = int.Parse(args[0]), MaxConnections = 64, MaxBodyBytes = 1 << 20,
    HeaderTimeout = TimeSpan.FromMilliseconds(args.Length > 1 ? int.Parse(args[1]) : 10000)
};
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
    int marks = request.Headers.Count(field => field.Name == "x-proxied" || field is { Name: "x-forwarded-for", Value: "192.0.2.7" });
    string line = $"{request.Method} {request.Target} {request.Body.Length} {sum} {note}";
    lock (log) log.Append(line).Append(marks == 1 ? " proxied\n" : " own\n");
    if (request.Path == "/none") return new HttpResponse(204);
    if (request.Path == "/large") return HttpResponse.Text(new string('l', 300000));
    // The last two stop after 30,000 of 300,000 bytes.
    bool fails = request.Path is "/fail" or "/fail-length";
    if (request.Path == "/stream" || fails)
        return HttpResponse.Stream(async (body, _) =>
        {
            for (int i = 0; i < 30; i++)
            {
                if (fails && i == 3) throw new IOException("The handler gave up");
                await body.WriteAsync(10000, span => { span.Fill((byte)'s'); return span.Length; });
            }
        }, request.Path == "/fail-length" ? 300000 : null);
    return HttpResponse.Text(line);
});
