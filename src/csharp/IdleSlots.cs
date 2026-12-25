using System;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

// Lets a listener whose slots are all taken close connections that are waiting
// for their next request. See spec/CONNECTIONS.md.
sealed class IdleSlots(Socket listener, int capacity, CancellationToken accepting, TimeProvider clock)
{
    // How often a full listener looks for a waiting client, and how long a
    // connection must have been idle before it can be closed for one.
    const int IntervalMs = 100;
    const int MaxBatch = 32;
    readonly Slot[] slots = new Slot[capacity];
    int taken, watching;

    // Whole milliseconds, like the interval they are compared with.
    static long Now(TimeProvider clock) => clock.GetTimestamp() / (clock.TimestampFrequency / 1000);

    internal sealed class Slot(TimeProvider clock)
    {
        const long Busy = -1;
        internal Socket? Peer;
        long since = Busy;

        internal long Since => Volatile.Read(ref since);
        internal void Wait() => Volatile.Write(ref since, Now(clock));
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

    internal Slot Add(int index) => slots[index] = new(clock);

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

    bool HasWaiter() => Volatile.Read(ref taken) == capacity && listener.Poll(0, SelectMode.SelectRead);

    async Task Watch()
    {
        try
        {
            while (Volatile.Read(ref taken) == capacity)
            {
                await Task.Delay(TimeSpan.FromMilliseconds(IntervalMs), clock, accepting);
                // A readable listener has a client in its queue. Without one,
                // idle connections cost nobody anything.
                if (HasWaiter()) CloseLongestIdle();
            }
        }
        // The next connection to fill the listener starts another watcher.
        catch (Exception ex) when (ex is OperationCanceledException or SocketException or ObjectDisposedException or OutOfMemoryException) { }
        Volatile.Write(ref watching, 0);
        if (Volatile.Read(ref taken) == capacity && !accepting.IsCancellationRequested) Start();
    }

    // Like nginx's ngx_drain_connections, close at most 32 of the longest
    // waiting eighth. A single queued client at 10,000 slots should not
    // displace 1,250 peers. See spec/CONNECTIONS.md and RFC 9112 §9.5.
    void CloseLongestIdle()
    {
        static int Compare((long Since, int Index) a, (long Since, int Index) b) => a.Since.CompareTo(b.Since);

        long latest = Now(clock) - IntervalMs;
        // Count every eligible peer, but retain only the oldest batch, in
        // order. Entries refer to stable slots and Close rechecks the stamp.
        Span<(long Since, int Index)> oldest = stackalloc (long, int)[MaxBatch];
        int eligible = 0;
        for (int i = 0; i < slots.Length; i++)
        {
            long since = slots[i].Since;
            if (since < 0 || since > latest) continue;
            var candidate = (since, i);
            int at = Math.Min(eligible++, MaxBatch);
            while (at > 0 && Compare(candidate, oldest[at - 1]) < 0)
            {
                if (at < MaxBatch) oldest[at] = oldest[at - 1];
                at--;
            }
            if (at < MaxBatch) oldest[at] = candidate;
        }

        // Scanning thousands of slots can outlast the queue or a busy peer.
        if (eligible == 0 || !HasWaiter()) return;
        int count = Math.Clamp(eligible / 8, 1, MaxBatch);
        for (int i = 0; i < count; i++) slots[oldest[i].Index].Close(oldest[i].Since);
    }
}
