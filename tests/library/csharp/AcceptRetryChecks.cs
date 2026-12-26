using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using Http11;

// The clock belongs to the host, so asking it for a timer can fail. That may not
// cost a connection slot, and may not stop the watch over idle connections (#240).
static class AcceptRetryChecks
{
    const int Slots = 4;
    static readonly TimeSpan Retry = TimeSpan.FromMilliseconds(40), Limit = TimeSpan.FromSeconds(5);

    // Refuses the timers of one length while told to, and counts them.
    sealed class RefusingClock(TimeSpan refused) : TimeProvider
    {
        internal volatile bool Refuse = true;
        internal int Refused;

        public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period)
        {
            if (Refuse && dueTime == refused)
            {
                Interlocked.Increment(ref Refused);
                throw new InvalidOperationException("no timer");
            }
            return base.CreateTimer(callback, state, dueTime, period);
        }
    }

    static Socket Listener()
    {
        int port;
        var listener = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        // Name the port. Linux gives up one it chose itself when the listener stops.
        using (var probe = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp))
        {
            probe.Bind(new IPEndPoint(IPAddress.Loopback, 0));
            port = ((IPEndPoint)probe.LocalEndPoint!).Port;
        }
        listener.Bind(new IPEndPoint(IPAddress.Loopback, port));
        listener.Listen();
        return listener;
    }

    static ValueTask<HttpResponse> Answer(HttpRequest request, CancellationToken cancellation) =>
        ValueTask.FromResult(new HttpResponse(204));

    static async Task<bool> Ask(Socket listener, List<TcpClient> held)
    {
        var peer = new TcpClient();
        held.Add(peer);
        try
        {
            await peer.ConnectAsync((IPEndPoint)listener.LocalEndPoint!).WaitAsync(Limit);
            await peer.GetStream().WriteAsync("GET / HTTP/1.1\r\nHost: a\r\n\r\n"u8.ToArray());
            var head = new byte[12];
            using var limit = new CancellationTokenSource(Limit);
            await peer.GetStream().ReadExactlyAsync(head, limit.Token);
            return head.AsSpan().SequenceEqual("HTTP/1.1 204"u8);
        }
        catch (Exception error) when (error is IOException or SocketException or OperationCanceledException or TimeoutException) { return false; }
    }

    // On Linux, closing a listener's receive side makes every accept fail until it
    // listens again. Call the system directly, so that the Socket object the server
    // borrowed keeps its own view of a listening socket.
    [DllImport("libc", SetLastError = true)] static extern int shutdown(int socket, int how);
    [DllImport("libc", SetLastError = true)] static extern int listen(int socket, int backlog);

    static void Native(int result)
    {
        if (result != 0) throw new SocketException(Marshal.GetLastPInvokeError());
    }

    static async Task FailedAccepts(bool graceful, bool recover)
    {
        using var listener = Listener();
        var clock = new RefusingClock(Retry);
        var options = new ServerOptions { MaxConnections = Slots, AcceptRetryDelay = Retry, TimeProvider = clock };
        using var stop = new CancellationTokenSource();
        Task host = graceful ? HttpServer.ListenGracefullyAsync(listener, options, Answer, stop.Token)
                             : HttpServer.ListenAsync(listener, options, Answer, stop.Token);
        List<TcpClient> held = [];
        try
        {
            if (!await Ask(listener, held)) throw new InvalidDataException("The listener did not serve before the fault");
            held[0].Dispose();
            var watch = Stopwatch.StartNew();
            Native(shutdown((int)listener.Handle, 0));
            while (Volatile.Read(ref clock.Refused) < Slots * 3 && watch.Elapsed < TimeSpan.FromSeconds(1)) await Task.Delay(5);
            int refused = Volatile.Read(ref clock.Refused);
            if (refused < Slots * 3)
                throw new InvalidDataException($"The slots asked for only {refused} timers. A refused timer ended some of them");
            // Each slot pauses 10 ms without a timer. Allow for one more round and a coarse clock.
            if (refused > Slots * (watch.ElapsedMilliseconds / 5 + 2))
                throw new InvalidDataException($"{refused} attempts in {watch.ElapsedMilliseconds} ms. The slots are spinning");
            if (recover)
            {
                clock.Refuse = false;
                Native(listen((int)listener.Handle, 16));
                for (int i = 0; i < Slots; i++)
                    if (!await Ask(listener, held)) throw new InvalidDataException($"{i} of {Slots} slots served after the fault");
            }
            // Without recovery the stop arrives while no accept and no timer works.
            foreach (var peer in held) peer.Dispose();
            stop.Cancel();
            try { await host.WaitAsync(Limit); }
            catch (OperationCanceledException) when (!graceful) { }
            if (graceful && await (Task<ShutdownResult>)host != ShutdownResult.Drained) throw new InvalidDataException("The stop did not drain");
        }
        finally { foreach (var peer in held) peer.Dispose(); }
    }

    // The watch over a full listener waits 100 ms between looks. An idle client must still make room.
    static async Task IdleWatch()
    {
        using var listener = Listener();
        var clock = new RefusingClock(TimeSpan.FromMilliseconds(100));
        using var stop = new CancellationTokenSource();
        var host = HttpServer.ListenGracefullyAsync(listener, new ServerOptions { MaxConnections = 1, TimeProvider = clock }, Answer, stop.Token);
        List<TcpClient> held = [];
        try
        {
            for (int i = 0; i < 3; i++)
                if (!await Ask(listener, held))
                    throw new InvalidDataException($"Client {i + 1} got no slot. A refused timer ended the watch over idle connections");
            if (Volatile.Read(ref clock.Refused) == 0) throw new InvalidDataException("The watch asked for no timer");
            foreach (var peer in held) peer.Dispose();
            stop.Cancel();
            await host.WaitAsync(Limit);
        }
        finally { foreach (var peer in held) peer.Dispose(); }
    }

    internal static async Task Check(string part)
    {
        if (part != "idle")
            foreach (bool graceful in new[] { false, true })
                foreach (bool recover in new[] { true, false })
                    await FailedAccepts(graceful, recover);
        if (part != "accept") await IdleWatch();
        Console.WriteLine(part switch
        {
            "accept" => $"All {Slots} slots retried without a timer and served again",
            "idle" => "An idle client made room without a timer",
            _ => $"All {Slots} slots retried without a timer and served again, and an idle client made room without one"
        });
    }
}
