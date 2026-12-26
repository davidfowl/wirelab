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
        if (command is not ["buffered" or "streaming", _])
            throw new InvalidDataException("Expected handler and handover interval");
        int interval = int.Parse(command[1]);
        int calls = 0;
        var running = Start(listener, command[0] == "streaming", (request, _) =>
        {
            Interlocked.Increment(ref calls);
            if (request.Method != "GET" || request.Path != (generation == "o" ? "/1" : "/3"))
                throw new InvalidDataException("Wrong generation");
            return ValueTask.FromResult(HttpResponse.Text($"{generation}:{request.Path[1]}:GET:0"));
        }, interval == 0 ? null : prepare, stop, TimeSpan.FromMilliseconds(interval));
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
