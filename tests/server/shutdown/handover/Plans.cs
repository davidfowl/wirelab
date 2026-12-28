using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

static partial class Sockets
{
    sealed class Routes(string label)
    {
        int calls;
        public int Calls => Volatile.Read(ref calls);

        HttpResponse Echo(string text)
        {
            Interlocked.Increment(ref calls);
            return HttpResponse.Text($"{label}:{text}");
        }

        public EndpointPlan Build() => new(Options with { MaxBodyBytes = 8 },
        [
            Endpoint.Buffered("GET", "/3", HeaderProjection.None, (_, _) => new(Echo("ok"))),
            Endpoint.Buffered("POST", "/2", HeaderProjection.None,
                (request, _) => new(Echo(Encoding.ASCII.GetString(request.Body.Span))),
                maxBodyBytes: 3, maxConcurrentRequests: 1),
            Endpoint.Streaming("POST", "/4", HeaderProjection.None, async (_, body, _) =>
            {
                byte[] data = new byte[4];
                int used = 0;
                while (!body.IsComplete) used += await body.ReadAsync(data.AsMemory(used));
                return Echo(Encoding.ASCII.GetString(data, 0, used));
            }, maxBodyBytes: 3)
        ]);
    }

    public static async Task PlanChild(int descriptor, string generation, int interval)
    {
        using var listener = new Socket(new SafeSocketHandle((IntPtr)descriptor, ownsHandle: true));
        using var prepare = new CancellationTokenSource();
        using var stop = new CancellationTokenSource();
        var routes = new Routes(generation);
        var plan = routes.Build();
        Console.WriteLine("ready");
        if (Console.ReadLine() != "go plan") throw new InvalidDataException("Expected go plan");
        var running = interval > 0
            ? plan.ListenGracefullyAsync(listener, prepare.Token, TimeSpan.FromMilliseconds(interval), stop.Token)
            : plan.ListenGracefullyAsync(listener, stop.Token);
        Console.WriteLine("go");
        if (interval > 0)
        {
            if (Console.ReadLine() != "prepare") throw new InvalidDataException("Expected prepare");
            // The only worker is already serving the admitted POST. No spare accept can race.
            prepare.Cancel();
            Console.WriteLine("prepared");
        }
        if (Console.ReadLine() != "stop") throw new InvalidDataException("Expected stop");
        stop.Cancel();
        Console.WriteLine("stopping");
        await Drained(running);
        Console.WriteLine("drained");
        Console.WriteLine($"{{\"handlers\":{routes.Calls}}}");
    }

    // A listener has its own connection slots. A reused plan must still
    // enforce one endpoint limit across both invocations before Continue.
    public static async Task Plans()
    {
        using var listener = Listen();
        using var prepare = new CancellationTokenSource();
        using var stop = new CancellationTokenSource();
        using var replace = new CancellationTokenSource();
        var routes = new Routes("a");
        var plan = routes.Build();
        using var unbound = new Socket(SocketType.Stream, ProtocolType.Tcp);
        try
        {
            await plan.ListenGracefullyAsync(unbound, new CancellationToken(true));
            throw new InvalidDataException("Accepted an unbound socket");
        }
        catch (ArgumentException ex) when (ex.ParamName == "listener") { }
        try
        {
            await plan.ListenGracefullyAsync(listener.Server, default, TimeSpan.Zero, new CancellationToken(true));
            throw new InvalidDataException("Accepted a zero preparation interval");
        }
        catch (ArgumentOutOfRangeException ex) when (ex.ParamName == "handoverTimeout") { }

        byte[] upload = "POST /2 HTTP/1.1\r\nHost: a\r\nConnection: close\r\nContent-Length: 3\r\nExpect: 100-continue\r\n\r\n"u8.ToArray();
        using var admitted = await Queue(listener, upload);
        var old = plan.ListenGracefullyAsync(listener.Server, prepare.Token, Preparation, stop.Token);
        await ExpectContinue(admitted);
        prepare.Cancel();
        using var waiting = await Queue(listener, upload);
        var next = plan.ListenGracefullyAsync(listener.Server, replace.Token);
        using (var reader = new StreamReader(waiting.GetStream()))
        {
            string wire = await reader.ReadToEndAsync().WaitAsync(Watchdog);
            if (!wire.StartsWith("HTTP/1.1 503 ", StringComparison.Ordinal) || routes.Calls != 0)
                throw new InvalidDataException("Replacement did not share the occupied endpoint slot");
        }

        stop.Cancel();
        await CompleteUpload(admitted);
        await Drained(old);
        using var retry = new TcpClient();
        await retry.ConnectAsync((IPEndPoint)listener.LocalEndpoint).WaitAsync(Watchdog);
        await retry.GetStream().WriteAsync(upload);
        await ExpectContinue(retry);
        await CompleteUpload(retry);
        replace.Cancel();
        await Drained(next);
        if (routes.Calls != 2) throw new InvalidDataException("Unexpected handler count");

        try
        {
            await plan.ListenAsync(listener.Server, replace.Token);
            throw new InvalidDataException("Lost immediate cancellation");
        }
        catch (OperationCanceledException ex) when (ex.CancellationToken == replace.Token) { }
        using var queued = await Queue(listener);
        using var accepted = await listener.AcceptTcpClientAsync().WaitAsync(Watchdog);
        Console.WriteLine("Shared endpoint admission, retry and host listener ownership passed.");
    }

    static async Task ExpectContinue(TcpClient client)
    {
        var expected = "HTTP/1.1 100 Continue\r\n\r\n"u8.ToArray();
        var actual = new byte[expected.Length];
        await client.GetStream().ReadExactlyAsync(actual).AsTask().WaitAsync(Watchdog);
        if (!actual.AsSpan().SequenceEqual(expected)) throw new InvalidDataException("Missing Continue");
    }

    static async Task CompleteUpload(TcpClient client)
    {
        await client.GetStream().WriteAsync("abc"u8.ToArray());
        if (!await Reply(client, "a:abc")) throw new InvalidDataException("Lost admitted upload");
    }
}
