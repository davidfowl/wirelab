using System;
using System.Diagnostics;
using Microsoft.Win32.SafeHandles;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Threading.Tasks.Sources;

// #295, spec/CONNECTIONS.md. One thread waits for the sockets of every
// listener and serves what it finds. .NET's own engine reads an event on one
// thread and continues the request on another, which cost more CPU than the
// request. A handler that blocks must not hold up other connections, so a
// second thread takes the watch over from a thread that is away too long.
// Linux only. Elsewhere the listener uses NetworkStream, as it does here with
// the AppContext switch Http11.PortableSockets.
sealed class SocketWatch
{
    internal static SocketWatch? Shared { get; } = Create();

    const int MaxEvents = 128;
    // How long a found connection can keep the watch from the others.
    const int AwayMs = 1;
    // After this long on one batch the thread pool gets the rest of it.
    static readonly long BatchTicks = Stopwatch.Frequency / 5000;
    // Handing a connection to the pool costs about 30 µs. Share a batch from
    // the start only when its requests cost clearly more. A 64 KiB reply does not.
    static readonly long HandTicks = Stopwatch.Frequency / 1_000_000 * 50;
    // After a handler blocked, the pool serves everything for a while. The
    // pause doubles while handlers keep blocking.
    const int FirstPauseMs = 10, LastPauseMs = 1000;

    const int Add = 1, Remove = 2, Change = 3;
    const uint In = 1, Out = 4, Hangup = 0x2018, Edge = 1u << 31;
    // The kernel packs struct epoll_event on x86 only.
    static readonly bool Packed = RuntimeInformation.ProcessArchitecture is Architecture.X64 or Architecture.X86;
    static readonly int Stride = Packed ? 12 : 16, DataAt = Packed ? 4 : 8;

    [DllImport("libc", SetLastError = true)] static extern int epoll_create1(int flags);
    [DllImport("libc", SetLastError = true)] static extern int epoll_ctl(int set, int operation, int fd, ref byte change);
    [DllImport("libc", SetLastError = true)] static extern int epoll_wait(int set, ref byte events, int count, int timeout);

    // What one epoll_wait found. Either thread claims an item by its index.
    sealed class Batch
    {
        internal readonly Side?[] Found = new Side?[2 * MaxEvents];
        internal int Count, Next;

        internal Side? Take()
        {
            if (Volatile.Read(ref Next) >= Count) return null;
            int index = Interlocked.Increment(ref Next) - 1;
            if (index >= Count) return null;
            var side = Found[index];
            Found[index] = null;
            return side;
        }
    }

    readonly int set;
    readonly Lock gate = new();
    (WatchedStream? Stream, uint Generation)[] table = new (WatchedStream?, uint)[64];
    int[] vacant = new int[64];
    int vacancies;

    // Even while somebody waits for events. Odd while they serve a batch.
    // The understudy makes an odd turn even to take the watch.
    long turn;
    Batch current = new();
    int asleep;
    readonly SemaphoreSlim call = new(0);
    // Threads that lost the watch and have not come back from a handler.
    int away;
    // The kernel's view of the thread that has the watch.
    volatile string? holder;
    int pauseMs = FirstPauseMs;
    // What a request cost lately. Only the thread with the watch uses it.
    long cost;
    long pausedUntil, lastTaken;

    SocketWatch(int set)
    {
        this.set = set;
        for (int i = table.Length - 1; i >= 0; i--) vacant[vacancies++] = i;
        Start(() => Watch(current));
        Start(StandBy);
    }

    static SocketWatch? Create()
    {
        if (!OperatingSystem.IsLinux() || AppContext.TryGetSwitch("Http11.PortableSockets", out bool portable) && portable) return null;
        const int CloseOnExec = 0x80000;
        try
        {
            int set = epoll_create1(CloseOnExec);
            return set < 0 ? null : new(set);
        }
        catch (Exception ex) when (ex is DllNotFoundException or EntryPointNotFoundException or OutOfMemoryException) { return null; }
    }

    static void Start(ThreadStart body)
    {
        // The first caller's context must not reach every later request.
        var thread = new Thread(static state =>
        {
            // #295. On Linux .NET 11 can keep a pre-start name only in managed
            // state. Name the running thread so /proc can count it as well.
            Thread.CurrentThread.Name = "HTTP watch";
            ((ThreadStart)state!)();
        }) { IsBackground = true };
        thread.UnsafeStart(body);
    }

    internal static WatchedStream? TryOpen(Socket socket) => Shared?.Open(socket);

    WatchedStream? Open(Socket socket)
    {
        socket.Blocking = false;
        var stream = new WatchedStream(this, socket);
        lock (gate)
        {
            if (vacancies == 0)
            {
                int size = table.Length;
                Array.Resize(ref table, 2 * size);
                Array.Resize(ref vacant, 2 * size);
                for (int i = 2 * size - 1; i >= size; i--) vacant[vacancies++] = i;
            }
            stream.Place = vacant[--vacancies];
            table[stream.Place].Stream = stream;
            stream.Generation = table[stream.Place].Generation;
        }
        if (Control(Add, stream, In | Hangup | Edge)) return stream;
        Forget(stream);
        socket.Blocking = true;
        return null;
    }

    bool Control(int operation, WatchedStream stream, uint events)
    {
        Span<byte> change = stackalloc byte[16];
        MemoryMarshal.Write(change, events);
        MemoryMarshal.Write(change[DataAt..], (ulong)stream.Generation << 32 | (uint)stream.Place);
        return epoll_ctl(set, operation, (int)stream.Socket.Handle, ref change[0]) == 0;
    }

    internal bool WatchWrites(WatchedStream stream) => Control(Change, stream, In | Out | Hangup | Edge);

    internal void Close(WatchedStream stream)
    {
        Control(Remove, stream, 0);
        Forget(stream);
    }

    void Forget(WatchedStream stream)
    {
        lock (gate)
        {
            // An event already read from the kernel can still name this place.
            ref var entry = ref table[stream.Place];
            entry.Stream = null;
            entry.Generation++;
            vacant[vacancies++] = stream.Place;
        }
    }

    // A thread that lost the processor, or that compiles or computes, is
    // late but not blocked. Only a sleeping one says something about handlers.
    static bool Sleeps(string? thread)
    {
        try
        {
            if (thread == null) return true;
            string stat = File.ReadAllText(thread);
            return stat[stat.LastIndexOf(')') + 2] != 'R';
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or IndexOutOfRangeException) { return true; }
    }

    static string? Myself()
    {
        try { return File.ResolveLinkTarget("/proc/thread-self", false) is { } link ? $"{link.FullName}/stat" : null; }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { return null; }
    }

    void Watch(Batch batch)
    {
        holder = Myself();
        var events = new byte[MaxEvents * Stride];
        while (true)
        {
            int found = epoll_wait(set, ref events[0], MaxEvents, -1);
            // Only a signal can interrupt the wait.
            if (found <= 0) continue;
            batch.Count = 0;
            lock (gate)
            {
                for (int i = 0; i < found; i++)
                {
                    var one = events.AsSpan(i * Stride, Stride);
                    uint what = MemoryMarshal.Read<uint>(one);
                    ulong who = MemoryMarshal.Read<ulong>(one[DataAt..]);
                    var entry = table[(uint)who];
                    if (entry.Stream is not { } stream || entry.Generation != who >> 32) continue;
                    if ((what & Hangup) != 0) stream.PeerEnded = true;
                    if ((what & (In | Hangup)) != 0 && stream.Reader.Report()) batch.Found[batch.Count++] = stream.Reader;
                    if ((what & (Out | Hangup)) != 0 && stream.Writer.Report()) batch.Found[batch.Count++] = stream.Writer;
                }
            }
            if (batch.Count == 0) continue;
            Volatile.Write(ref batch.Next, 0);
            long mine = turn + 1;
            Interlocked.Exchange(ref turn, mine);
            if (Volatile.Read(ref asleep) != 0 && Interlocked.Exchange(ref asleep, 0) != 0) call.Release();

            long start = Stopwatch.GetTimestamp();
            bool pool = start < Volatile.Read(ref pausedUntil) || Volatile.Read(ref away) >= Environment.ProcessorCount;
            bool share = cost > HandTicks;
            int served = 0;
            while (batch.Take() is { } side)
            {
                if (pool || served != 0 && (share || Stopwatch.GetTimestamp() - start > BatchTicks))
                {
                    pool = true;
                    ThreadPool.UnsafeQueueUserWorkItem(side, preferLocal: false);
                    continue;
                }
                served++;
                side.Execute();
            }
            if (served != 0) cost += ((Stopwatch.GetTimestamp() - start) / served - cost) / 16;
            if (Interlocked.CompareExchange(ref turn, mine + 1, mine) == mine) continue;
            // Somebody else has the watch now.
            Interlocked.Decrement(ref away);
            return;
        }
    }

    // Sleep until a batch begins. If the same batch is still being served
    // after AwayMs, its thread is stuck in a handler. Take the watch from it.
    void StandBy()
    {
        long seen;
        while (true)
        {
            Interlocked.Exchange(ref asleep, 1);
            if ((Volatile.Read(ref turn) & 1) == 0 || Interlocked.Exchange(ref asleep, 0) == 0) call.Wait();
            do
            {
                seen = Volatile.Read(ref turn);
                Thread.Sleep(AwayMs);
                if ((seen & 1) != 0 && Interlocked.CompareExchange(ref turn, seen + 1, seen) == seen)
                {
                    TakeOver();
                    return;
                }
            } while ((Volatile.Read(ref turn) & 1) != 0);
        }
    }

    void TakeOver()
    {
        Interlocked.Increment(ref away);
        if (Sleeps(holder))
        {
            long now = Stopwatch.GetTimestamp();
            pauseMs = Stopwatch.GetElapsedTime(lastTaken, now).TotalMilliseconds < 8 * pauseMs
                ? Math.Min(2 * pauseMs, LastPauseMs) : FirstPauseMs;
            lastTaken = now;
            Volatile.Write(ref pausedUntil, now + pauseMs * Stopwatch.Frequency / 1000);
        }
        while (current.Take() is { } side) ThreadPool.UnsafeQueueUserWorkItem(side, preferLocal: false);
        current = new();
        Start(StandBy);
        Watch(current);
    }

    // One direction of a connection. It has at most one operation at a time.
    internal abstract class Side(WatchedStream stream) : IThreadPoolWorkItem
    {
        // Ready means that the kernel reported something since the last try.
        const int Idle = 0, Ready = 1, Waiting = 2;
        int state = Ready;
        protected readonly WatchedStream Stream = stream;
        protected ManualResetValueTaskSourceCore<int> Result;
        CancellationTokenRegistration registration;
        CancellationToken token;

        // Edge-triggered events are reported once. Keep one that nobody waits for.
        internal bool Report() => Interlocked.Exchange(ref state, Ready) == Waiting;

        // Forget the reports up to now. Anything newer is reported again.
        protected bool Consume() => Volatile.Read(ref state) == Ready && Interlocked.Exchange(ref state, Idle) == Ready;

        // One try, after Consume. False means that the socket has to be ready first.
        protected abstract bool Try(out int count, out Exception? error);

        // The same after a report, which can answer without asking the kernel.
        protected virtual bool TryReported(out int count, out Exception? error) => Try(out count, out error);

        // Called after a first try failed.
        protected void Begin(CancellationToken cancellation)
        {
            Result.Reset();
            token = cancellation;
            // Before anybody can complete the operation. A callback that comes
            // too early finds nothing to cancel, and Wait looks again.
            registration = cancellation.UnsafeRegister(static side => ((Side)side!).Cancel(), this);
            Wait();
        }

        void Wait()
        {
            while (Interlocked.CompareExchange(ref state, Waiting, Idle) != Idle)
            {
                Consume();
                if (!Try(out int count, out var error)) continue;
                Complete(count, error);
                return;
            }
            if (token.IsCancellationRequested) Cancel();
        }

        void Cancel()
        {
            // A report that came first wins. Its bytes must reach the reader.
            if (Interlocked.CompareExchange(ref state, Idle, Waiting) != Waiting) return;
            // The caller of Cancel must not run the connection.
            ThreadPool.UnsafeQueueUserWorkItem(static side =>
                side.Result.SetException(new OperationCanceledException(side.token)), this, preferLocal: false);
        }

        // The socket was reported while the operation waited.
        public void Execute()
        {
            Consume();
            if (TryReported(out int count, out var error)) Complete(count, error);
            else Wait();
        }

        void Complete(int count, Exception? error)
        {
            if (error != null) Result.SetException(error);
            else Result.SetResult(count);
        }

        protected int Finish(short version)
        {
            // Waits for a callback in progress, so it cannot reach the next operation.
            registration.Dispose();
            registration = default;
            token = default;
            return Result.GetResult(version);
        }
    }
}

// The listener's connection. Reads and writes go straight to the socket and
// wait on the watch only when the kernel has nothing or takes nothing.
sealed class WatchedStream : Stream
{
    readonly SocketWatch watch;
    internal readonly Socket Socket;
    internal int Place;
    internal uint Generation;
    // The peer has shut its side or reset the connection. No later event is
    // certain, so from now on every read asks the kernel.
    internal volatile bool PeerEnded;
    internal readonly ReadSide Reader;
    internal readonly WriteSide Writer;
    bool closed;

    internal WatchedStream(SocketWatch watch, Socket socket)
    {
        (this.watch, Socket) = (watch, socket);
        Reader = new(this);
        Writer = new(this);
    }

    internal bool DataAvailable => Socket.Available > 0;

    static IOException Failed(SocketError error)
    {
        var inner = new SocketException((int)error);
        return new(inner.Message, inner);
    }

    internal sealed class ReadSide(WatchedStream stream) : SocketWatch.Side(stream), IValueTaskSource<int>
    {
        Memory<byte> destination;
        // The last read filled its window, so more can be there without a new report.
        bool more;

        protected override bool Try(out int count, out Exception? error)
        {
            count = Stream.Socket.Receive(destination.Span, SocketFlags.None, out var status);
            error = null;
            if (status == SocketError.WouldBlock)
            {
                more = false;
                return false;
            }
            if (status != SocketError.Success) error = Failed(status);
            // Like nginx, take a short read to mean that the kernel has no more.
            more = count == destination.Length;
            return true;
        }

        // An empty read only waits for bytes, and .NET would peek at one. The
        // report says enough. The next read asks the kernel in any case.
        protected override bool TryReported(out int count, out Exception? error)
        {
            if (!destination.IsEmpty) return Try(out count, out error);
            (count, error, more) = (0, null, true);
            return true;
        }

        internal ValueTask<int> Read(Memory<byte> into, CancellationToken token)
        {
            if (token.IsCancellationRequested) return ValueTask.FromCanceled<int>(token);
            destination = into;
            if ((Consume() | more | Stream.PeerEnded) && Try(out int count, out var error))
            {
                destination = default;
                return error == null ? new(count) : ValueTask.FromException<int>(error);
            }
            Begin(token);
            return new(this, Result.Version);
        }

        int IValueTaskSource<int>.GetResult(short version)
        {
            destination = default;
            return Finish(version);
        }

        ValueTaskSourceStatus IValueTaskSource<int>.GetStatus(short version) => Result.GetStatus(version);
        void IValueTaskSource<int>.OnCompleted(Action<object?> then, object? state, short version, ValueTaskSourceOnCompletedFlags flags) =>
            Result.OnCompleted(then, state, version, flags);
    }

    internal sealed class WriteSide(WatchedStream stream) : SocketWatch.Side(stream), IValueTaskSource, IValueTaskSource<int>
    {
        // The second part follows the first.
        ReadOnlyMemory<byte> source, rest;
        bool watched, fileFollows;
        ArraySegment<byte>[]? pair;
        SafeFileHandle? file;
        long at;
        int left;

        [DllImport("libc", SetLastError = true)] static extern nint sendfile(int to, nint from, ref long offset, nint count);
        [DllImport("libc")] static extern nint send(int to, ref byte bytes, nint count, int flags);

        // #417. Without MSG_MORE the head leaves in a packet of its own, and
        // the client wakes up once for it and again for the file.
        int SendAhead(ReadOnlySpan<byte> head)
        {
            const int DontWait = 0x40, NoSignal = 0x4000, More = 0x8000;
            return (int)send((int)Stream.Socket.Handle, ref MemoryMarshal.GetReference(head), head.Length, DontWait | NoSignal | More);
        }

        // #417. Completes with the number of bytes that the kernel did not take.
        // The caller copies those, and then sees why.
        bool TryFile(out int count)
        {
            const int Interrupted = 4, Again = 11;
            count = 0;
            while (left != 0)
            {
                nint sent = sendfile((int)Stream.Socket.Handle, file!.DangerousGetHandle(), ref at, left);
                if (sent > 0)
                {
                    left -= (int)sent;
                    continue;
                }
                int error = sent == 0 ? 0 : Marshal.GetLastPInvokeError();
                if (error == Interrupted) continue;
                if (error == Again)
                {
                    if (watched) return false;
                    watched = true;
                    if (Stream.watch.WatchWrites(Stream)) return false;
                }
                break;
            }
            count = left;
            return true;
        }

        internal ValueTask<int> Send(SafeFileHandle from, long offset, int length, CancellationToken token)
        {
            if (token.IsCancellationRequested) return ValueTask.FromCanceled<int>(token);
            // The offset below is 64 bits wide, and so is off_t only there.
            if (!Environment.Is64BitProcess) return new(length);
            // Whatever the application does, the descriptor stays ours until the end.
            bool held = false;
            from.DangerousAddRef(ref held);
            (file, at, left) = (from, offset, length);
            Consume();
            if (TryFile(out int count))
            {
                Release();
                return new(count);
            }
            Begin(token);
            return new(this, Result.Version);
        }

        void Release()
        {
            file?.DangerousRelease();
            file = null;
        }

        int IValueTaskSource<int>.GetResult(short version)
        {
            try { return Finish(version); }
            finally { Release(); }
        }

        ValueTaskSourceStatus IValueTaskSource<int>.GetStatus(short version) => Result.GetStatus(version);
        void IValueTaskSource<int>.OnCompleted(Action<object?> then, object? state, short version, ValueTaskSourceOnCompletedFlags flags) =>
            Result.OnCompleted(then, state, version, flags);

        protected override bool Try(out int count, out Exception? error)
        {
            error = null;
            if (file != null) return TryFile(out count);
            count = 0;
            while (true)
            {
                if (source.IsEmpty)
                {
                    if (rest.IsEmpty) return true;
                    (source, rest) = (rest, default);
                }
                int sent = fileFollows ? SendAhead(source.Span) : 0;
                SocketError status = SocketError.Success;
                // If that sends nothing, the ordinary call says why.
                if (sent > 0) { }
                else if (!rest.IsEmpty && MemoryMarshal.TryGetArray(source, out var one) && MemoryMarshal.TryGetArray(rest, out var two))
                {
                    pair ??= new ArraySegment<byte>[2];
                    (pair[0], pair[1]) = (one, two);
                    sent = Stream.Socket.Send(pair, SocketFlags.None, out status);
                    pair[0] = pair[1] = default;
                }
                else sent = Stream.Socket.Send(source.Span, SocketFlags.None, out status);
                if (status == SocketError.WouldBlock)
                {
                    // Few replies get here, so the set learns of them late. It
                    // reports at once if there is room by now.
                    if (watched) return false;
                    watched = true;
                    if (Stream.watch.WatchWrites(Stream)) return false;
                    status = SocketError.NoBufferSpaceAvailable;
                }
                if (status != SocketError.Success)
                {
                    error = Failed(status);
                    return true;
                }
                int first = Math.Min(sent, source.Length);
                source = source[first..];
                rest = rest[(sent - first)..];
            }
        }

        internal ValueTask Write(ReadOnlyMemory<byte> from, ReadOnlyMemory<byte> then, CancellationToken token, bool beforeFile = false)
        {
            if (token.IsCancellationRequested) return ValueTask.FromCanceled(token);
            (source, rest, fileFollows) = (from, then, beforeFile);
            Consume();
            if (Try(out _, out var error))
            {
                source = rest = default;
                return error == null ? default : ValueTask.FromException(error);
            }
            Begin(token);
            return new(this, Result.Version);
        }

        void IValueTaskSource.GetResult(short version)
        {
            source = rest = default;
            Finish(version);
        }

        ValueTaskSourceStatus IValueTaskSource.GetStatus(short version) => Result.GetStatus(version);
        void IValueTaskSource.OnCompleted(Action<object?> then, object? state, short version, ValueTaskSourceOnCompletedFlags flags) =>
            Result.OnCompleted(then, state, version, flags);
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default) =>
        Reader.Read(buffer, cancellationToken);
    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken cancellationToken = default) =>
        Writer.Write(buffer, default, cancellationToken);
    internal ValueTask<int> SendFileAsync(SafeFileHandle file, long offset, int length, CancellationToken token) =>
        Writer.Send(file, offset, length, token);
    // A head and its body in one call to the kernel.
    internal ValueTask WriteAsync(ReadOnlyMemory<byte> first, ReadOnlyMemory<byte> second, CancellationToken token) =>
        Writer.Write(first, second, token);
    // The kernel may keep the head until SendFileAsync adds the file.
    internal ValueTask WriteBeforeFileAsync(ReadOnlyMemory<byte> head, CancellationToken token) =>
        Writer.Write(head, default, token, beforeFile: true);
    public override Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken) =>
        ReadAsync(buffer.AsMemory(offset, count), cancellationToken).AsTask();
    public override Task WriteAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken) =>
        WriteAsync(buffer.AsMemory(offset, count), cancellationToken).AsTask();
    public override int Read(byte[] buffer, int offset, int count) => ReadAsync(buffer, offset, count, default).GetAwaiter().GetResult();
    public override void Write(byte[] buffer, int offset, int count) => WriteAsync(buffer, offset, count, default).GetAwaiter().GetResult();
    public override void Flush() { }
    public override Task FlushAsync(CancellationToken cancellationToken) => Task.CompletedTask;

    // The connection has finished its operations by now.
    protected override void Dispose(bool disposing)
    {
        if (!closed) watch.Close(this);
        closed = true;
        base.Dispose(disposing);
    }

    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
}
