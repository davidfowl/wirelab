using System.Net.Sockets;
using Http11;

// port, name, optional listening descriptor. Every reply carries the name, so the client knows who served it.
// Stops on stdin EOF, then prints the result and how often a handler ran.
byte name = (byte)args[1][0];
long calls = 0;
using var stop = new CancellationTokenSource();
var options = new ServerOptions { Port = int.Parse(args[0]), MaxConnections = 64, Backlog = 1024, ShutdownTimeout = TimeSpan.FromSeconds(5) };
RequestHandler handle = async (request, token) =>
{
    await Task.CompletedTask;
    Interlocked.Increment(ref calls);
    // A large reply is likely to be on its way when the stop arrives.
    if (request.Path == "/large")
        return HttpResponse.Stream(async (body, _) =>
        {
            for (int i = 0; i < 512; i++) await body.WriteAsync(16384, span => { span.Fill(name); return span.Length; });
        }, 512 * 16384);
    return HttpResponse.Text($"{(char)name}{request.QueryString}{request.Body.Length}");
};
using var listener = args.Length == 3
    ? new Socket(new SafeSocketHandle((nint)int.Parse(args[2]), ownsHandle: true))
    : null;
var serving = listener is null
    ? HttpServer.ListenGracefullyAsync(options, handle, stop.Token)
    : HttpServer.ListenGracefullyAsync(listener, options, handle, stop.Token);
_ = Task.Run(() => { Console.In.ReadToEnd(); stop.Cancel(); });
var result = await serving;
Console.WriteLine($"{result} {calls}");
