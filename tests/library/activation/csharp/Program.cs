using Http11;
using System.Net.Sockets;

// The parent remains the owner of the listening endpoint. This child owns
// only its inherited descriptor and lends it to the public API.
if (args is ["--check"])
{
    await ListenerChecks.Run();
    await ExpiredDrain.Check();
    return;
}
if (args is not [var descriptor, "A" or "B"]) throw new ArgumentException();
using var handle = new SafeSocketHandle((nint)int.Parse(descriptor), ownsHandle: true);
using var listener = new Socket(handle);
using var stop = new CancellationTokenSource();
var options = new ServerOptions
{
    Port = 0, Backlog = 0, MaxConnections = 1, ShutdownTimeout = TimeSpan.FromSeconds(10)
};
var label = (byte)args[1][0];
var serving = HttpServer.ListenGracefullyAsync(listener, options, (request, _) =>
{
    var reply = new byte[1 + request.Body.Length];
    reply[0] = label;
    request.Body.CopyTo(reply.AsMemory(1));
    return ValueTask.FromResult(new HttpResponse(200, reply));
}, stop.Token);
if (serving.IsCompleted) throw new InvalidOperationException($"Unexpected startup result: {await serving}");
Console.WriteLine("ready");
if (Console.ReadLine() != "stop") throw new InvalidOperationException("Expected stop");
stop.Cancel();
Console.WriteLine("draining");
if (await serving != ShutdownResult.Drained || listener.SafeHandle.IsClosed)
    throw new InvalidOperationException("Listener was closed or failed to drain");
Console.WriteLine("drained");
