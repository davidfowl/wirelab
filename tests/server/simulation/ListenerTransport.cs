using System.Net;
using System.Net.Sockets;

namespace Simulation;

// The test build aliases transport types and records the accepting slot. Slot accounting, idle
// selection, the parser, drain and shutdown still run in the server sources.
public sealed class ScriptedSocket : IDisposable
{
    readonly Queue<ScriptedSocket> backlog = [];
    readonly Queue<TaskCompletionSource<ScriptedSocket>> pending = [];
    internal readonly ScriptedStream Stream = new();
    internal bool FailNextAccept;
    internal int Slot = -1, HoldFirstSlots;
    // Let the test hold an already selected read across watcher ticks.
    internal TaskCompletionSource<int>? HeldRead;
    internal CancellationToken HeldToken;
    internal bool HoldDrain;
    internal int Attempts, Accepts, Disposals, Retirements, Fin, ReadAttempts;
    internal int Queued => backlog.Count;
    // A reply can sample the queue just before the waiting client arrives.
    internal bool SampledEarly;

    // #121. Bytes can be queued on the socket while the outstanding read
    // still awaits completion. Deliver exactly those bytes when scheduled.
    byte[] buffered = [];
    internal int AvailabilityChecks, WorkerChecks;
    internal bool HasInput => buffered.Length != 0;
    public int Available
    {
        get { AvailabilityChecks++; return buffered.Length; }
    }
    internal void QueueInput(ReadOnlySpan<byte> bytes)
    {
        if (buffered.Length != 0) throw new InvalidOperationException("Input already queued");
        buffered = bytes.ToArray();
    }

    internal void DeliverInput()
    {
        var bytes = buffered;
        buffered = [];
        Stream.Feed(bytes);
    }

    // Metadata checked by RequireListener and the accepted socket setup.
    public SocketType SocketType => SocketType.Stream;
    public ProtocolType ProtocolType => ProtocolType.Tcp;
    public bool Blocking { get; set; }
    public bool NoDelay { get; set; }
    // Set when the server gives up on a reply (#436). A close is one count here either way.
    public LingerOption? LingerState { get; set; }
    public object GetSocketOption(SocketOptionLevel level, SocketOptionName name) =>
        level == SocketOptionLevel.Socket && name == SocketOptionName.AcceptConnection ? 1 : 0;

    public EndPoint? RemoteEndPoint { get; private init; }

    public int Send(ReadOnlySpan<byte> data, SocketFlags flags, out SocketError error)
    {
        if (Blocking || flags != SocketFlags.None) throw new InvalidOperationException();
        Stream.Write(data.ToArray(), 0, data.Length);
        error = SocketError.Success;
        return data.Length;
    }

    internal ScriptedSocket Connect(string address = "127.0.0.1")
    {
        ObjectDisposedException.ThrowIf(Disposals != 0, this);
        var peer = new ScriptedSocket { RemoteEndPoint = new IPEndPoint(IPAddress.Parse(address), 5000) };
        while (pending.TryDequeue(out var accept))
            if (accept.TrySetResult(peer)) return peer;
        backlog.Enqueue(peer);
        return peer;
    }

    public async ValueTask<ScriptedSocket> AcceptAsync(int index, CancellationToken token)
    {
        Attempts++;
        token.ThrowIfCancellationRequested();
        if (FailNextAccept)
        {
            FailNextAccept = false;
            throw new SocketException((int)SocketError.ConnectionAborted);
        }
        if (!backlog.TryDequeue(out var peer))
        {
            var next = new TaskCompletionSource<ScriptedSocket>();
            pending.Enqueue(next);
            using var cancel = token.UnsafeRegister(static (state, ct) =>
                ((TaskCompletionSource<ScriptedSocket>)state!).TrySetCanceled(ct), next);
            peer = await next.Task;
        }
        peer.Slot = index;
        if (index < peer.HoldFirstSlots)
        {
            peer.HeldRead = new();
            peer.HoldDrain = true;
        }
        Accepts++;
        return peer;
    }

    public bool Poll(int microseconds, SelectMode mode) =>
        mode == SelectMode.SelectRead && microseconds == 0 ? Queued > 0 && !SampledEarly : throw new NotSupportedException();

    public void Shutdown(SocketShutdown how)
    {
        if (how == SocketShutdown.Receive)
        {
            Retirements++;
            if (!HoldDrain) Stream.End();
        }
        else if (how == SocketShutdown.Send) Fin++;
        else throw new NotSupportedException();
    }

    public ValueTask<int> ReceiveAsync(Memory<byte> buffer, SocketFlags flags, CancellationToken token) =>
        Stream.ReadAsync(buffer, token);

    public void Dispose() => Disposals++;
}

sealed class ScriptedNetworkStream(ScriptedSocket socket, bool ownsSocket) : Stream
{
    // #157. Count the cancelled worker's final sample separately from
    // watcher probes. Delivery can still be delayed after a positive sample.
    public bool DataAvailable
    {
        get { socket.WorkerChecks++; return socket.HasInput; }
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token)
    {
        // These schedules hold the positive-size receive, including across
        // retirement. Complete the empty readiness probe synchronously without
        // consuming a scripted byte or counting it as a data read (#296).
        if (buffer.IsEmpty) return ValueTask.FromResult(0);
        socket.ReadAttempts++;
        if (socket.HeldRead is { Task.IsCompleted: false } held)
        {
            socket.HeldToken = token;
            buffer.Span[0] = (byte)'G'; // Visible to the parser only if the read returns 1.
            return new(held.Task);
        }
        return socket.Stream.ReadAsync(buffer, token);
    }
    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token) =>
        socket.Stream.WriteAsync(buffer, token);
    public override Task FlushAsync(CancellationToken token) => socket.Stream.FlushAsync(token);
    protected override void Dispose(bool disposing)
    {
        if (disposing && ownsSocket) socket.Dispose();
        base.Dispose(disposing);
    }
    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
    public override void Flush() => throw new NotSupportedException();
    public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
}

// The bound listener and the borrowed listener share the same backlog model.
sealed class ScriptedListener : IDisposable
{
    internal static ScriptedSocket? Bound;
    public ScriptedListener(IPAddress address, int port) => Bound = Server;
    public ScriptedSocket Server { get; } = new();
    public void Start(int backlog) { }
    public void Stop() => Server.Dispose();
    public void Dispose() { if (Server.Disposals == 0) Stop(); }
}
