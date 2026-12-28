using System.Net.Sockets;
using Http11;

// Linux supervisor test. Inherit the kernel queue, never an accepted peer.
// Both children use this build. The generation label travels on the wire.
static partial class Sockets
{
    public static async Task Child(int descriptor, string generation)
    {
        using var listener = new Socket(new SafeSocketHandle((IntPtr)descriptor, ownsHandle: true));
        using var prepare = new CancellationTokenSource();
        using var stop = new CancellationTokenSource();
        Console.WriteLine("ready");
        string[] command = (Console.ReadLine() ?? "").Split(' ');
        if (command is not ["buffered" or "streaming" or "projected", _])
            throw new InvalidDataException("Expected handler and handover interval");
        int interval = int.Parse(command[1]);
        int calls = 0;
        ValueTask<HttpResponse> ReplyTo(string method, string path)
        {
            Interlocked.Increment(ref calls);
            if (method != "GET" || path != (generation == "o" ? "/1" : "/3"))
                throw new InvalidDataException("Wrong generation");
            return ValueTask.FromResult(HttpResponse.Text($"{generation}:{path[1]}:GET:0"));
        }

        var timeout = TimeSpan.FromMilliseconds(interval);
        Task<ShutdownResult> running;
        if (command[0] == "projected")
        {
            var plan = HeaderProjection.Select("Host");
            ValueTask<HttpResponse> Handle(ProjectedRequest request, CancellationToken _) =>
                request.SelectedHeaders is [{ Name: "host", Value: "a" }]
                    ? ReplyTo(request.Method, request.Path)
                    : throw new InvalidDataException("Expected only Host");
            running = interval == 0
                ? HttpServer.ListenProjectedGracefullyAsync(listener, Options, plan, Handle, stop.Token)
                : HttpServer.ListenProjectedGracefullyAsync(listener, Options, plan, Handle, prepare.Token, timeout, stop.Token);
        }
        else
            running = Start(listener, command[0] == "streaming", (request, _) => ReplyTo(request.Method, request.Path),
                interval == 0 ? null : prepare, stop, timeout);
        Console.WriteLine("go");
        switch (Console.ReadLine())
        {
            case "prepare" when interval > 0:
                prepare.Cancel();
                Console.WriteLine("preparing");
                break;
            case "stop":
                stop.Cancel();
                Console.WriteLine("stopping");
                break;
            default: throw new InvalidDataException("Expected prepare or stop");
        }
        await Drained(running);
        Console.WriteLine("drained");
        Console.WriteLine(calls);
    }
}
