using System.Text;
using Microsoft.AspNetCore.Http.Features;

// The origin of comparison/proxies on Kestrel. Argument: port.
// It answers like ../csharp/Program.cs, without the paths that fail.
var log = new StringBuilder();
var builder = WebApplication.CreateSlimBuilder();
builder.Logging.ClearProviders();
builder.WebHost.UseUrls($"http://127.0.0.1:{args[0]}");
var app = builder.Build();
app.Run(async context =>
{
    var (request, response) = (context.Request, context.Response);
    if (request.Path == "/log")
    {
        string text;
        lock (log) { text = log.ToString(); log.Clear(); }
        await response.WriteAsync(text);
        return;
    }
    using var body = new MemoryStream();
    await request.Body.CopyToAsync(body);
    uint sum = 0;
    foreach (byte b in body.ToArray()) sum = sum * 31 + b;
    string note = request.SupportsTrailers() && request.CheckTrailersAvailable() ? request.GetTrailer("X-Note").ToString() : "";
    int marks = request.Headers["X-Proxied"].Count + request.Headers["X-Forwarded-For"].Count(value => value == "192.0.2.7");
    string target = context.Features.Get<IHttpRequestFeature>()!.RawTarget;
    string line = $"{request.Method} {target} {body.Length} {sum} {(note == "" ? "-" : note)}";
    lock (log) log.Append(line).Append(marks == 1 ? " proxied\n" : " own\n");
    switch (request.Path)
    {
        case "/none": response.StatusCode = 204; break;
        case "/large":
            response.ContentLength = 300000;
            if (request.Method != "HEAD") await response.WriteAsync(new string('l', 300000));
            break;
        case "/stream":
            for (int i = 0; i < 30; i++) await response.WriteAsync(new string('s', 10000));
            break;
        default:
            response.ContentLength = Encoding.UTF8.GetByteCount(line);
            await response.WriteAsync(line);
            break;
    }
});
app.Run();
