using System.Buffers;

namespace Simulation;

// A connection with no socket. A read waits until the test feeds bytes, ends
// the input or the server cancels. Continuations run on the feeding thread.
sealed class ScriptedStream : Stream
{
    readonly object gate = new();
    readonly Queue<byte[]> pending = new();
    readonly ArrayBufferWriter<byte> output = new(256);
    TaskCompletionSource<bool>? waiter, writer;
    bool holding;
    int offset;
    bool ended;

    /// <summary>Called when the server gives up on a write the client was not reading.</summary>
    public Action? WriteAbandoned;

    public byte[] Written { get { lock (output) return output.WrittenSpan.ToArray(); } }
    public int Reads { get; private set; }
    /// <summary>The server has taken every byte fed so far and waits for more.</summary>
    public bool Waiting { get { lock (gate) return pending.Count == 0 && waiter != null; } }

    public void Feed(ReadOnlySpan<byte> bytes)
    {
        if (bytes.IsEmpty) return;
        lock (gate) pending.Enqueue(bytes.ToArray());
        Wake();
    }

    public void End()
    {
        lock (gate) ended = true;
        Wake();
    }

    void Wake()
    {
        TaskCompletionSource<bool>? waiting;
        lock (gate)
        {
            waiting = waiter;
            waiter = null;
        }
        // Outside the lock. The server continues on this thread.
        waiting?.TrySetResult(true);
    }

    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        while (true)
        {
            token.ThrowIfCancellationRequested();
            TaskCompletionSource<bool> waiting;
            lock (gate)
            {
                if (pending.Count != 0)
                {
                    Reads++;
                    byte[] head = pending.Peek();
                    int count = Math.Min(buffer.Length, head.Length - offset);
                    head.AsSpan(offset, count).CopyTo(buffer.Span);
                    offset += count;
                    if (offset == head.Length)
                    {
                        pending.Dequeue();
                        offset = 0;
                    }
                    return count;
                }
                if (ended) return 0;
                waiting = waiter = new TaskCompletionSource<bool>();
            }
            using var cancelled = token.UnsafeRegister(static (state, token) =>
                ((TaskCompletionSource<bool>)state!).TrySetCanceled(token), waiting);
            await waiting.Task;
        }
    }

    // A client that has stopped reading. Writes wait until it resumes or
    // the server gives up.
    public void HoldWrites() { lock (gate) holding = true; }

    public void ReleaseWrites()
    {
        TaskCompletionSource<bool>? waiting;
        lock (gate)
        {
            holding = false;
            waiting = writer;
            writer = null;
        }
        waiting?.TrySetResult(true);
    }

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        while (true)
        {
            token.ThrowIfCancellationRequested();
            TaskCompletionSource<bool> waiting;
            lock (gate)
            {
                if (!holding) break;
                waiting = writer ??= new TaskCompletionSource<bool>();
            }
            using var cancelled = token.UnsafeRegister(static (state, token) =>
                ((TaskCompletionSource<bool>)state!).TrySetCanceled(token), waiting);
            try { await waiting.Task; }
            catch (OperationCanceledException)
            {
                WriteAbandoned?.Invoke();
                throw;
            }
        }
        lock (output) output.Write(buffer.Span);
    }

    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
    // Stream's default FlushAsync posts to the thread pool, outside the
    // scheduler. A completed write already reached this in-memory peer.
    public int Flushes { get; private set; }
    public override void Flush() => Flushes++;
    public override Task FlushAsync(CancellationToken token)
    {
        if (token.IsCancellationRequested) return Task.FromCanceled(token);
        Flush();
        return Task.CompletedTask;
    }

    public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    public override void Write(byte[] buffer, int offset, int count) { lock (output) output.Write(buffer.AsSpan(offset, count)); }
}
