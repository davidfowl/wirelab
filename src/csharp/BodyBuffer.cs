using System;
using System.Buffers;
using System.Collections.Generic;
using System.IO;
using Http11;

// RFC 9112 §6.3. Expose only the bytes received, never the length a peer
// promised. Pump checks the configured per-request limit before each append.
internal sealed class BodyBuffer : IDisposable
{
    // Cap rental size independently of the body limit (bench/UPLOADS.md).
    // Only the tail can be partial. Every preceding block is full.
    const int MaxBlockBytes = 128 * 1024;
    List<byte[]>? full;
    byte[] tail = [];
    int used, count;
    bool pooled;

    public long Length => count;

    public ReadOnlyMemory<byte> Written
    {
        get
        {
            if (full != null) Materialize(count);
            return tail.AsMemory(0, count);
        }
    }

    // A handler can retain its body beyond dispatch or cancellation.
    // Return every staging block before handing out a private array.
    public ReadOnlyMemory<byte> Retain()
    {
        if (pooled) Materialize(count);
        return tail.AsMemory(0, count);
    }

    public void Append(ReadOnlySpan<byte> bytes, int fixedLength = 0)
    {
        if (bytes.Length > Limits.BodyBytes - count) throw new InvalidDataException();
        while (!bytes.IsEmpty)
        {
            if (used == tail.Length) Grow(fixedLength);
            int take = Math.Min(bytes.Length, tail.Length - used);
            bytes[..take].CopyTo(tail.AsSpan(used));
            used += take;
            count += take;
            bytes = bytes[take..];
        }
    }

    // Our client reads a long fixed reply straight into this storage. Begin
    // with a private array if half of the length is here already. Otherwise
    // rent a block, so that a promised length alone claims at most this much.
    const int FirstWindowBytes = 32 * 1024;
    public void Begin(int received, int declared)
    {
        if (CanMaterialize(received, declared)) Materialize(declared);
        else
        {
            tail = ArrayPool<byte>.Shared.Rent(FirstWindowBytes);
            pooled = true;
        }
    }

    // The caller reads at most this many bytes into Window, then calls Received.
    public Memory<byte> Window(int fixedLength)
    {
        if (used == tail.Length) Grow(fixedLength);
        return tail.AsMemory(used);
    }

    public void Received(int bytes)
    {
        if (bytes > Limits.BodyBytes - count || bytes > tail.Length - used) throw new InvalidDataException();
        used += bytes;
        count += bytes;
    }

    // For a large fixed upload at least half must already be staged.
    // This decision runs at block boundaries. See lean/BodyStorage.lean.
    static bool CanMaterialize(int received, int declared) =>
        declared > received && (declared <= Limits.ReadBufferBytes || declared <= 2 * received);

    void Grow(int fixedLength)
    {
        if (count != 0 && !pooled) throw new InvalidOperationException("Body already materialized");
        if (CanMaterialize(count, fixedLength))
        {
            Materialize(fixedLength);
            return;
        }
        int size = Math.Clamp(count, Limits.ReadBufferBytes, MaxBlockBytes);
        var next = ArrayPool<byte>.Shared.Rent(size);
        if (count != 0) (full ??= []).Add(tail);
        tail = next;
        used = 0;
        pooled = true;
    }

    void Materialize(int capacity)
    {
        var result = GC.AllocateUninitializedArray<byte>(capacity);
        var remaining = result.AsSpan(0, count);
        if (full != null)
        {
            foreach (var block in full)
            {
                block.CopyTo(remaining);
                remaining = remaining[block.Length..];
            }
        }
        tail.AsSpan(0, used).CopyTo(remaining);
        ReleaseBlocks();
        tail = result;
        used = count;
    }

    void ReleaseBlocks()
    {
        if (full != null)
        {
            foreach (var block in full) ArrayPool<byte>.Shared.Return(block, clearArray: true);
            full = null;
        }
        if (pooled) ArrayPool<byte>.Shared.Return(tail, clearArray: true);
        pooled = false;
    }

    public void Dispose()
    {
        ReleaseBlocks();
        tail = [];
        count = used = 0;
    }
}
