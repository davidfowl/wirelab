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
        internal const long Retiring = -2;
        bool closing;
        CancellationTokenSource? pending;
        internal Socket? Peer;
        long since = Busy;

        internal long Since => Volatile.Read(ref since);
        // RFC 9112 §9.5 permits an idle close. Our first-byte policy (#119)
        // protects a read that already returned, even before Resume runs.
        // Reuse one linked source across uncontested waits on this socket.
        internal CancellationToken Wait(CancellationToken lifetime)
        {
            pending ??= CancellationTokenSource.CreateLinkedTokenSource(lifetime);
            var token = pending.Token;
            Volatile.Write(ref since, Now(clock));
            return token;
        }

        internal void Resume()
        {
            // If the watcher won it now owns the old source, even if it
            // hasn't called Cancel yet. Never pass that token to a later read.
            // #145. A positive read returns to Busy. A cancelled idle
            // read holds its selection through teardown until Release.
            if (Interlocked.Exchange(ref since, closing ? Retiring : Busy) == Retiring) pending = null;
        }

        internal void Release()
        {
            closing = false;
            Resume();
            pending?.Dispose();
            pending = null;
            Peer = null;
        }

        internal bool Close(long seen)
        {
            // The scan read Since with acquire semantics. Capture the source
            // BEFORE claiming that stamp. The worker can advance immediately.
            var read = pending;
            // #121. The socket can already have the next GET while its
            // pending read is still waiting for a worker. Defer to that
            // reader. Zero available bytes is only a snapshot, so keep
            // the stamp check and the positive-read rule from #119.
            try
            {
                if (Peer?.Available > 0) return false;
            }
            catch (Exception ex) when (ex is SocketException or ObjectDisposedException)
            {
                return false;
            }
            if (Interlocked.CompareExchange(ref since, Retiring, seen) != seen) return false;
            using (read) read!.Cancel();
            return true;
        }

        // Only the worker that observed a cancelled read may end input.
        // Otherwise a split request could lose its suffix and get a 400.
        internal void EndIdleRead()
        {
            closing = true;
            try { Peer?.Shutdown(SocketShutdown.Receive); }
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
        // Publish the vacancy before clearing Retiring. A scan that
        // sees the cleared stamp must also recheck capacity in HasWaiter.
        Interlocked.Decrement(ref taken);
        slot.Release();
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
            // Poll cannot tell a new arrival from the previous waiter.
            // Do not select another batch until the first one resolves.
            if (since == Slot.Retiring) return;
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
        // A readable or resumed peer cannot use up the only opportunity
        // to free a slot. Try the next oldest within the same bounded set.
        for (int i = 0; i < Math.Min(eligible, MaxBatch) && count > 0; i++)
            if (slots[oldest[i].Index].Close(oldest[i].Since)) count--;
    }
}
