using System.Buffers;
using System.Collections.Concurrent;
using System.Diagnostics.Tracing;
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

// #331. A request that waits for its reply holds no pooled buffer. What it
// returns is cleared. The timer it reuses belongs to one exchange at a time.
static class WaitingClientChecks
{
    const int Connections = 32;
    const string Marker = "marker-7d1f";
    static readonly byte[] MarkerBytes = Encoding.Latin1.GetBytes(Marker);
    static readonly byte[] Reply = Encoding.Latin1.GetBytes($"HTTP/1.1 200 OK\r\nX-Note: {Marker}\r\nContent-Length: 2\r\n\r\nok");

    public static async Task Check()
    {
        // First, while no thread has kept an array that we do not know.
        await Cleared();
        await Buffers("GET");
        await Buffers("POST");
        await Clock();
        Console.WriteLine($"{2 * Connections} waiting requests held no buffer, 3 reused deadlines passed");
    }

    static ClientRequest Request(string method, string target)
    {
        var request = new ClientRequest(method, target) { Body = method == "POST" ? "hello"u8.ToArray() : default };
        request.Headers.Add(new("X-Note", Marker));
        return request;
    }

    static async Task Buffers(string method)
    {
        using var meter = new Meter();
        await using var origin = new Origin();
        var clients = new List<ClientConnection>();
        for (int i = 0; i < Connections; i++) clients.Add(await origin.Connect(TimeSpan.FromSeconds(20)));
        // The first read of a socket may look for bytes before it waits.
        foreach (var client in clients) Good(await client.SendAsync(Request(method, "/")));
        var waiting = clients.Select(client => client.SendAsync(Request(method, "/hold")).AsTask()).ToArray();
        await origin.Held(Connections);
        for (int turn = 0; meter.Out != 0; turn++)
        {
            if (turn == 200) throw new Exception($"{Connections} waiting requests hold {meter.Out} buffers");
            await Task.Delay(10);
        }
        origin.Release();
        foreach (var reply in await Task.WhenAll(waiting)) Good(reply);
        foreach (var client in clients) await client.DisposeAsync();
        if (meter.Seen < 2 * Connections || meter.Out != 0) throw new Exception($"{meter.Out} of {meter.Seen} buffers did not come back");
    }

    // One connection, so that nobody writes to an array as we look at it.
    static async Task Cleared()
    {
        // Put arrays into the pool that we know, then look at each as it comes back.
        var known = Enumerable.Range(0, 256).Select(_ => ArrayPool<byte>.Shared.Rent(8192)).ToArray();
        foreach (var array in known) ArrayPool<byte>.Shared.Return(array, clearArray: true);
        using var meter = new Meter { Known = known.ToDictionary(array => array.GetHashCode()) };
        await using var origin = new Origin();
        await using var client = await origin.Connect(TimeSpan.FromSeconds(20));
        for (int i = 0; i < 100; i++) Good(await client.SendAsync(Request(i % 2 == 0 ? "GET" : "POST", "/")));
        if (meter.Looked < 200) throw new Exception($"Looked at only {meter.Looked} returned buffers");
        if (meter.Dirty != 0) throw new Exception($"{meter.Dirty} returned buffers still hold a message");
    }

    static async Task Clock()
    {
        await using var origin = new Origin();
        await using var client = await origin.Connect(TimeSpan.FromMilliseconds(500));
        using var first = new CancellationTokenSource();
        Good(await client.SendAsync(Request("GET", "/"), first.Token));
        await Task.Delay(700);
        Good(await Try(client.SendAsync(Request("GET", "/")), "An old deadline ended a new request"));
        var second = client.SendAsync(Request("GET", "/hold"));
        await origin.Held(1);
        first.Cancel();
        origin.Release();
        Good(await Try(second, "An old caller cancelled a new request"));
        origin.Again();
        try { await client.SendAsync(Request("GET", "/hold")).AsTask().WaitAsync(TimeSpan.FromSeconds(10)); }
        catch (OperationCanceledException) { return; }
        catch (TimeoutException) { }
        throw new Exception("A reused deadline did not end the request");
    }

    static async Task<ClientResponse> Try(ValueTask<ClientResponse> send, string problem)
    {
        try { return await send; }
        catch (Exception error) { throw new Exception(problem, error); }
    }

    static void Good(ClientResponse reply)
    {
        if (reply.StatusCode != 200 || !reply.Body.Span.SequenceEqual("ok"u8)) throw new Exception("Wrong reply");
    }

    // Answers every request, but /hold only after Release.
    sealed class Origin : IAsyncDisposable
    {
        readonly TcpListener listener = new(IPAddress.Loopback, 0);
        readonly Task accepting;
        TaskCompletionSource gate = new(TaskCreationOptions.RunContinuationsAsynchronously);
        int held;

        public Origin()
        {
            listener.Start(Connections);
            accepting = Accept();
        }

        public async Task<ClientConnection> Connect(TimeSpan timeout)
        {
            var socket = new Socket(SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
            await socket.ConnectAsync(listener.LocalEndpoint);
            return new(new NetworkStream(socket, ownsSocket: true), "test", new ClientOptions { ExchangeTimeout = timeout });
        }

        public async Task Held(int count)
        {
            for (int turn = 0; Volatile.Read(ref held) < count; turn++)
            {
                if (turn == 500) throw new Exception("The requests did not arrive");
                await Task.Delay(10);
            }
        }

        public void Release() => gate.SetResult();
        public void Again() => gate = new(TaskCreationOptions.RunContinuationsAsynchronously);

        async Task Accept()
        {
            try { while (true) _ = Serve(await listener.AcceptSocketAsync()); }
            catch (Exception error) when (error is SocketException or ObjectDisposedException) { }
        }

        async Task Serve(Socket socket)
        {
            using var owned = socket;
            var input = new byte[4096];
            try
            {
                while (true)
                {
                    int size = 0;
                    string text = "";
                    while (!(text.Contains("\r\n\r\n") && (!text.StartsWith("POST") || text.EndsWith("hello"))))
                    {
                        int count = await socket.ReceiveAsync(input.AsMemory(size));
                        if (count == 0) return;
                        text = Encoding.Latin1.GetString(input, 0, size += count);
                    }
                    if (text.Contains(" /hold "))
                    {
                        Interlocked.Increment(ref held);
                        await gate.Task;
                    }
                    await socket.SendAsync(Reply);
                }
            }
            catch (SocketException) { }
        }

        public async ValueTask DisposeAsync()
        {
            listener.Stop();
            await accepting;
        }
    }

    // Counts the 8 KiB arrays that are out of the shared byte pool.
    sealed class Meter : EventListener
    {
        readonly ConcurrentDictionary<int, bool> rented = new();
        int seen, looked, dirty;
        public Dictionary<int, byte[]> Known { get; init; } = [];
        public int Looked => looked;
        public int Dirty => dirty;
        public int Out => rented.Count;
        public int Seen => seen;

        protected override void OnEventSourceCreated(EventSource source)
        {
            if (source.Name == "System.Buffers.ArrayPoolEventSource") EnableEvents(source, EventLevel.Verbose);
        }

        protected override void OnEventWritten(EventWrittenEventArgs e)
        {
            if (rented == null || e.Payload is not { Count: >= 3 } values || (int)values[1]! != 8192 ||
                (int)values[2]! != ArrayPool<byte>.Shared.GetHashCode()) return;
            if (e.EventName == "BufferRented")
            {
                rented[(int)values[0]!] = true;
                Interlocked.Increment(ref seen);
            }
            else if (e.EventName == "BufferReturned")
            {
                rented.TryRemove((int)values[0]!, out _);
                if (Known?.GetValueOrDefault((int)values[0]!) is not { } array) return;
                Interlocked.Increment(ref looked);
                if (array.AsSpan().IndexOf(MarkerBytes) >= 0) Interlocked.Increment(ref dirty);
            }
        }
    }
}
