using System;
using System.Collections.Generic;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

// Lets a listener whose slots are all taken close connections that are waiting
// for their next request. See spec/CONNECTIONS.md.
sealed class IdleSlots(Socket listener, int capacity, CancellationToken accepting)
{
    // How often a full listener looks for a waiting client, and how long a
    // connection must have been idle before it can be closed for one.
    const int IntervalMs = 100;
    readonly Slot[] slots = new Slot[capacity];
    int taken, watching;

    internal sealed class Slot
    {
        const long Busy = -1;
        internal Socket? Peer;
        long since = Busy;

        internal long Since => Volatile.Read(ref since);
        internal void Wait() => Volatile.Write(ref since, Environment.TickCount64);
        internal void Resume() => Volatile.Write(ref since, Busy);

        // Ending input makes the pending read return EOF. Bytes that already
        // arrived are still delivered, so a request that got here first is
        // served and the connection closes after it.
        internal void Close(long seen)
        {
            // Read the peer first. After the exchange the slot can already
            // belong to a new connection.
            var peer = Peer;
            if (Interlocked.CompareExchange(ref since, Busy, seen) != seen) return;
            try { peer?.Shutdown(SocketShutdown.Receive); }
            catch (Exception ex) when (ex is SocketException or ObjectDisposedException) { }
        }
    }

    internal Slot Add(int index) => slots[index] = new();

    internal void Take(Slot slot, Socket peer)
    {
        slot.Peer = peer;
        if (Interlocked.Increment(ref taken) == capacity) Start();
    }

    internal void Release(Slot slot)
    {
        slot.Resume();
        slot.Peer = null;
        Interlocked.Decrement(ref taken);
    }

    void Start()
    {
        if (Interlocked.Exchange(ref watching, 1) == 0) _ = Watch();
    }

    async Task Watch()
    {
        try
        {
            while (Volatile.Read(ref taken) == capacity)
            {
                await Task.Delay(IntervalMs, accepting);
                // A readable listener has a client in its queue. Without one,
                // idle connections cost nobody anything.
                if (Volatile.Read(ref taken) == capacity && listener.Poll(0, SelectMode.SelectRead)) CloseLongestIdle();
            }
        }
        // The next connection to fill the listener starts another watcher.
        catch (Exception ex) when (ex is OperationCanceledException or SocketException or ObjectDisposedException or OutOfMemoryException) { }
        Volatile.Write(ref watching, 0);
        if (Volatile.Read(ref taken) == capacity && !accepting.IsCancellationRequested) Start();
    }

    // Close up to an eighth of the idle connections at once, as nginx does in
    // ngx_drain_connections, so a long queue does not wait one interval each.
    void CloseLongestIdle()
    {
        long latest = Environment.TickCount64 - IntervalMs;
        var idle = new List<(long Since, Slot Slot)>();
        foreach (var slot in slots)
            if (slot.Since is >= 0 and var since && since <= latest) idle.Add((since, slot));
        idle.Sort(static (a, b) => a.Since.CompareTo(b.Since));
        for (int i = 0; i < Math.Max(1, idle.Count / 8) && i < idle.Count; i++) idle[i].Slot.Close(idle[i].Since);
    }
}
