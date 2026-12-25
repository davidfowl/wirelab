#nullable enable
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

static class EarlyHintsChecks
{
    const string Style = "</style.css>; rel=preload; as=style";
    const string Script = "</app.js>; rel=preload; as=script";

    public static async Task Listen(int port)
    {
        using var listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        Console.WriteLine("ready");
        await HttpServer.ListenAsync(listener.Server, new ServerOptions(), (request, _) =>
        {
            if (request.Target == "/next") return ValueTask.FromResult(new HttpResponse(204));
            if (request.Target != "/hints" || (request.Method == "POST" && !request.Body.Span.SequenceEqual("abc"u8)))
                throw new InvalidDataException();
            return ValueTask.FromResult(HttpResponse.EarlyHints(Style, async token =>
            {
                if (await Console.In.ReadLineAsync(token) != "next") throw new InvalidDataException();
                return HttpResponse.EarlyHints(Script, async stop =>
                {
                    if (await Console.In.ReadLineAsync(stop) != "finish") throw new InvalidDataException();
                    return new HttpResponse(200, "hello"u8.ToArray());
                });
            }));
        });
    }
}
