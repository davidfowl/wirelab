// Files PORT FILE [copy|long]. Replies with parts of one file (#417).
using Http11;
using Microsoft.Win32.SafeHandles;

string path = args[1];
if (args.Length > 2 && args[2] == "copy") AppContext.SetSwitch("Http11.PortableSockets", true);
using SafeFileHandle shared = Open();
SafeFileHandle Open() => File.OpenHandle(path, share: FileShare.ReadWrite | FileShare.Delete);

await HttpServer.ListenAsync(new ServerOptions
{
    Port = int.Parse(args[0]),
    MaxConnections = 64,
    HandlerTimeout = TimeSpan.FromMilliseconds(500),
    // One deadline covers a whole reply, and "long" sends more than 4 GiB.
    WriteTimeout = TimeSpan.FromSeconds(args.Length > 2 && args[2] == "long" ? 60 : 1)
}, async (request, token) =>
{
    // /what/offset/length
    string[] part = request.Path.Split('/');
    if (part[1] == "health") return HttpResponse.Text("up");
    long offset = long.Parse(part[2]);
    long length = long.Parse(part[3]);
    switch (part[1])
    {
        case "part": return HttpResponse.File(Open(), offset, length);
        case "shared": return HttpResponse.File(shared, offset, length, leaveOpen: true);
        case "status": return HttpResponse.File(Open(), offset, 0, (int)length);
        case "unsendable": return HttpResponse.File(Open(), offset, length, 304);
        case "unusable":
            var gone = Open();
            gone.Dispose();
            return HttpResponse.File(gone, offset, length);
        case "trailers":
            var response = HttpResponse.File(Open(), offset, length);
            response.Trailers.Add(new("X-Note", "end"));
            return response;
        case "field":
            var refused = HttpResponse.File(Open(), offset, length);
            refused.Headers.Add(new("Content-Length", "1"));
            return refused;
        case "hints":
            return HttpResponse.EarlyHints("</a>; rel=preload", _ => ValueTask.FromResult(HttpResponse.File(Open(), offset, length)));
        case "late":
            // Ignores its token, like a handler stuck in a slow call.
            await Task.Delay(900, CancellationToken.None);
            return HttpResponse.File(Open(), offset, length);
        default: return new HttpResponse(404);
    }
});
