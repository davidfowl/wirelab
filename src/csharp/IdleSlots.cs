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
    // While finished requests keep making room, a peer must be silent for
    // this long before it loses its connection without a warning (#264).
    const int QuietMs = 1000;
    readonly Slot[] slots = new Slot[capacity];
    int taken, watching;

    // #264. One claim at a time to make room for the client in the queue,
    // by a finished reply or by the watcher. It lapses after an interval
    // so a peer that never reads its last reply cannot hold it.
    const long Free = -1;
    long claim = Free, probed = Free, swept = Free;
    int moving;

    // Only the watcher owns this cursor. Never retain a socket or a
    // cancellation source between polls. See #152 and lean/IdleSweep.lean.
    ((long Since, int Index) Last, long Cutoff)? continuation;

    // All waits and scans share one epoch. Custom timestamps can start
    // below zero, where the slot stores Busy and Retiring. Keep the system
    // clock's absolute millisecond stamps for comparison with socket traces.
    readonly IdleClock stamps = new(clock);

    internal sealed class IdleClock(TimeProvider provider)
    {
        readonly long origin = provider == TimeProvider.System ? 0 : provider.GetTimestamp();
        readonly ulong frequency = checked((ulong)provider.TimestampFrequency);

        internal long Now() => Milliseconds(provider.GetTimestamp());

        internal long Milliseconds(long timestamp)
        {
            // Monotone ticks, including a crossing of the signed boundary.
            ulong ticks = unchecked((ulong)(timestamp - origin));
            if (frequency % 1000 == 0)
                return checked((long)(ticks / (frequency / 1000)));
            return checked((long)((UInt128)ticks * 1000 / frequency));
        }
    }

    internal sealed class Slot(IdleClock stamps, IdleSlots? owner = null)
    {
        internal Slot(TimeProvider clock) : this(new IdleClock(clock)) { }

        const long Busy = -1;
        internal const long Retiring = -2;
        CancellationTokenSource? pending;
        internal Socket? Peer;
        long since = Busy;
        // Only the worker that owns this slot uses these two. Admitted is a
        // raw timestamp, because whole milliseconds can hide almost one.
        internal long Admitted, Claim = Free;

        internal bool HandOver(bool served) => owner?.HandOver(this, served) == true;

        internal long Since => Volatile.Read(ref since);
        // RFC 9112 §9.5 permits an idle close. Our first-byte policy (#119)
        // protects a read that already returned, even before Resume runs.
        // Reuse one linked source across uncontested waits on this socket.
        internal CancellationToken Wait(CancellationToken lifetime)
        {
            pending ??= CancellationTokenSource.CreateLinkedTokenSource(lifetime);
            var token = pending.Token;
            Volatile.Write(ref since, stamps.Now());
            return token;
        }

        internal void Resume()
        {
            // If the watcher won it now owns the old source, even if it
            // hasn't called Cancel yet. Never pass that token to a later read.
            if (Interlocked.Exchange(ref since, Busy) == Retiring) pending = null;
        }

        internal void Release()
        {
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

        // #436. We gave up on a reply. An ordinary close would leave what the
        // client has not taken in the kernel for minutes, and not tell it.
        // With no time to linger the close is a reset and frees that at once.
        internal void Abandon()
        {
            try { if (Peer is { } peer) peer.LingerState = new LingerOption(true, 0); }
            catch (Exception ex) when (ex is SocketException or ObjectDisposedException) { }
        }

        // Only the worker that observed a cancelled read may end input.
        // Otherwise a split request could lose its suffix and get a 400.
        internal void EndIdleRead()
        {
            try { Peer?.Shutdown(SocketShutdown.Receive); }
            catch (Exception ex) when (ex is SocketException or ObjectDisposedException) { }
        }
    }

    internal Slot Add(int index) => slots[index] = new(stamps, this);

    internal void Take(Slot slot, Socket peer)
    {
        slot.Peer = peer;
        slot.Admitted = clock.GetTimestamp();
        if (Interlocked.Increment(ref taken) == capacity) Start();
    }

    internal void Release(Slot slot)
    {
        // Publish the vacancy before clearing Retiring. A scan that
        // sees the cleared stamp must also recheck capacity in HasWaiter.
        Interlocked.Decrement(ref taken);
        slot.Release();
        if (slot.Claim == Free) return;
        // The vacancy is visible, so the next claim needs another waiter.
        Volatile.Write(ref moving, 1);
        Interlocked.CompareExchange(ref claim, Free, slot.Claim);
        slot.Claim = Free;
    }

    bool TryClaim(long now)
    {
        long held = Volatile.Read(ref claim);
        return (held == Free || now - held >= IntervalMs) &&
            Interlocked.CompareExchange(ref claim, now, held) == held;
    }

    // RFC 9112 §9.6. A reply can say that it is the last one on a connection,
    // which an idle close cannot. Ask after reading a whole request and before
    // writing its reply. Each peer gets an interval of service first, and
    // listeners with room or without a queue keep every connection (#264).
    bool HandOver(Slot slot, bool served)
    {
        if (Volatile.Read(ref taken) != capacity) return false;
        long read = clock.GetTimestamp();
        if (clock.GetElapsedTime(slot.Admitted, read) < TimeSpan.FromMilliseconds(IntervalMs)) return false;
        long now = stamps.Milliseconds(read);
        // At most one probe of the listener per millisecond.
        long last = Volatile.Read(ref probed);
        if (last == now || Interlocked.CompareExchange(ref probed, now, last) != last) return false;
        try
        {
            // The peer may have sent its next request already. Serve it here,
            // unless it has had its share.
            if (!HasWaiter() || !served && slot.Peer?.Available > 0 || !TryClaim(now)) return false;
        }
        catch (Exception ex) when (ex is SocketException or ObjectDisposedException)
        {
            return false;
        }
        slot.Claim = now;
        Volatile.Write(ref moving, 1);
        return true;
    }

    void Start()
    {
        if (Interlocked.Exchange(ref watching, 1) == 0) _ = Watch();
    }

    bool HasWaiter() => Volatile.Read(ref taken) == capacity && listener.Poll(0, SelectMode.SelectRead);

    async Task Watch()
    {
        continuation = null;
        try
        {
            while (Volatile.Read(ref taken) == capacity)
            {
                try
                {
                    await Task.Delay(TimeSpan.FromMilliseconds(IntervalMs), clock, accepting);
                }
                catch (Exception) when (!accepting.IsCancellationRequested)
                {
                    // Without a timer, look sooner. The first look runs on the
                    // thread that filled the listener, so give that back (#240).
                    await Task.Yield();
                    Wire.TimerlessPause(TimeSpan.FromMilliseconds(IntervalMs));
                }
                // A readable listener has a client in its queue. Without one,
                // idle connections cost nobody anything.
                if (HasWaiter()) CloseLongestIdle();
                else
                {
                    continuation = null;
                    Volatile.Write(ref moving, 0);
                }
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
        static int Compare((long Since, int Index) a, (long Since, int Index) b)
        {
            int age = a.Since.CompareTo(b.Since);
            return age != 0 ? age : a.Index.CompareTo(b.Index);
        }

        // An announced close has no race with the next request. Prefer it as
        // long as replies finish, and still retire peers silent for a second.
        long now = stamps.Now();
        long latest = now - (Interlocked.Exchange(ref moving, 0) != 0 ? QuietMs : IntervalMs);
        var page = continuation;
        continuation = null;
        // Freeze the age boundary so fresh waits cannot extend a sweep.
        // Every poll still checks all slots for an outstanding retirement.
        long cutoff = Math.Min(page?.Cutoff ?? latest, latest);
        Span<(long Since, int Index)> oldest = stackalloc (long, int)[MaxBatch];
        int eligible = 0;
        for (int i = 0; i < slots.Length; i++)
        {
            long since = slots[i].Since;
            // Poll cannot tell a new arrival from the previous waiter.
            // Do not select another batch until the first one resolves.
            if (since == Slot.Retiring) return;
            if (since < 0 || since > cutoff) continue;
            var candidate = (since, i);
            if (page is { } previous && Compare(candidate, previous.Last) <= 0) continue;
            int at = Math.Min(eligible++, MaxBatch);
            while (at > 0 && Compare(candidate, oldest[at - 1]) < 0)
            {
                if (at < MaxBatch) oldest[at] = oldest[at - 1];
                at--;
            }
            if (at < MaxBatch) oldest[at] = candidate;
        }

        // Scanning thousands of slots can outlast the queue or a busy peer.
        // A reply that already claimed the waiter leaves nothing to do here.
        // Any reads selected by our own last claim have settled by now.
        Interlocked.CompareExchange(ref claim, Free, swept);
        if (eligible == 0 || !HasWaiter() || !TryClaim(now)) return;
        swept = now;
        int budget = Math.Clamp(eligible / 8, 1, MaxBatch);
        int count = budget;
        for (int i = 0; i < Math.Min(eligible, MaxBatch) && count > 0; i++)
            if (slots[oldest[i].Index].Close(oldest[i].Since)) count--;

        // A full page of readable peers must not hide a silent peer
        // forever. Resume only when every probe failed and more remain.
        // Any successful claim restores oldest-first selection (#145).
        if (count != budget) return;
        // Nobody gave up a slot, so let the next finished reply do it.
        Interlocked.CompareExchange(ref claim, Free, now);
        if (eligible > MaxBatch) continuation = (oldest[^1], cutoff);
    }
}
