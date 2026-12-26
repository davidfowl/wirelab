using System.Net;
using System.Net.Sockets;
using Simulation;

// #152. Exercise the production watcher's Poll, Available and cancellation
// against TCP. Hold the first reads before issuing Receive, so the queued
// bytes cannot migrate into user buffers while the watcher scans.
// IdleSlots.cs calls this from Server.cs, which this program does not compile.
// Only a timer that throws reaches it, and ManualClock never throws.
static class Wire
{
    internal static void TimerlessPause(TimeSpan wanted) =>
        throw new InvalidOperationException($"The watcher lost its timer for {wanted}");
}

static class Program
{
    static readonly TimeSpan Guard = TimeSpan.FromSeconds(5);

    static Socket Open() => new(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp)
    {
        ReceiveTimeout = (int)Guard.TotalMilliseconds,
        SendTimeout = (int)Guard.TotalMilliseconds
    };

    static void Check(bool ok, string reason)
    {
        if (!ok) throw new InvalidDataException(reason);
    }

    static void ReadMarker(Socket socket, byte expected)
    {
        Span<byte> value = stackalloc byte[1];
        Check(socket.Poll(Guard, SelectMode.SelectRead) && socket.Receive(value) == 1 && value[0] == expected,
              "Missing or changed TCP byte");
    }

    static void Run(int readable, int expectedPoll)
    {
        using var listener = Open();
        listener.Bind(new IPEndPoint(IPAddress.Loopback, 0));
        listener.Listen(1);
        var address = listener.LocalEndPoint!;
        var clock = new ManualClock { HoldTimers = false };
        using var stop = new CancellationTokenSource();
        int capacity = readable + 1;
        var watcher = new IdleSlots(listener, capacity, stop.Token, clock);
        var clients = new List<Socket>();
        var slots = new List<IdleSlots.Slot>();
        var reads = new List<CancellationToken>();
        try
        {
            for (int i = 0; i < capacity; i++)
            {
                var client = Open();
                clients.Add(client);
                client.Connect(address);
                var server = listener.Accept();
                var slot = watcher.Add(i);
                watcher.Take(slot, server);
                slots.Add(slot);
                reads.Add(slot.Wait(stop.Token));
                if (i == readable) break;
                Check(client.Send("G"u8) == 1 && server.Poll(Guard, SelectMode.SelectRead)
                      && server.Available == 1, "Failed to queue G before polling");
            }

            var silent = slots[^1];
            var receive = silent.Peer!.ReceiveAsync(new byte[1], SocketFlags.None, reads[^1]).AsTask();
            using var waiter = Open();
            waiter.Connect(address);
            Check(waiter.Send("W"u8) == 1 && listener.Poll(Guard, SelectMode.SelectRead), "No waiting client");

            int poll = 0;
            while (!reads[^1].IsCancellationRequested && poll < 10)
            {
                clock.Advance(TimeSpan.FromMilliseconds(100));
                poll++;
                for (int i = 0; i < readable; i++)
                    Check(!reads[i].IsCancellationRequested && slots[i].Peer!.Available == 1,
                          "A readable peer lost its token or byte");
                Check(listener.Poll(0, SelectMode.SelectRead), "Lost queued waiter");
            }
            Check(reads[^1].IsCancellationRequested,
                  $"Silent slot behind {readable} readable peers still waiting after {poll} polls");
            Check(poll == expectedPoll, $"Expected cancellation on poll {expectedPoll}, got {poll}");
            try
            {
                receive.WaitAsync(Guard).GetAwaiter().GetResult();
                throw new InvalidDataException("Silent receive completed without cancellation");
            }
            catch (OperationCanceledException e) when (e.CancellationToken == reads[^1]) { }

            // Act as the worker only after observing a cancelled receive.
            // The marker exchange checks slot reuse, not HTTP dispatch.
            silent.EndIdleRead();
            silent.Peer.Dispose();
            watcher.Release(silent);
            var next = listener.Accept();
            watcher.Take(silent, next);
            ReadMarker(next, (byte)'W');
            Check(next.Send("R"u8) == 1, "Waiter reply failed");
            ReadMarker(waiter, (byte)'R');
            for (int i = 0; i < readable; i++) ReadMarker(slots[i].Peer!, (byte)'G');
            Console.WriteLine($"{readable} queued G bytes intact, silent receive cancelled on poll {poll}, waiter replied");
        }
        finally
        {
            stop.Cancel();
            foreach (var slot in slots)
            {
                slot.Peer?.Dispose();
                if (slot.Peer != null) watcher.Release(slot);
            }
            foreach (var client in clients) client.Dispose();
        }
    }

    static int Main()
    {
        try
        {
            Run(31, 1);
            Run(32, 2);
            Run(127, 4);
            return 0;
        }
        catch (InvalidDataException e)
        {
            Console.Error.WriteLine(e.Message);
            return 1;
        }
    }
}
