using System;
using System.Buffers;
using System.IO;
using Http11;

// RFC 9112 §6.3. Expose only the bytes received, never the length a peer
// promised. Pump checks the configured per-request limit before each append.
internal sealed class BodyBuffer : IDisposable
{
    byte[] storage = [];
    int count;
    bool pooled;

    public long Length => count;
    public ReadOnlyMemory<byte> Written => storage.AsMemory(0, count);

    // A handler can retain its body beyond dispatch or even cancellation.
    // Only privately owned arrays may escape the connection.
    public ReadOnlyMemory<byte> Retain() => pooled ? Written.ToArray() : Written;

    public void Append(ReadOnlySpan<byte> bytes, int fixedLength = 0)
    {
        if (bytes.Length > Limits.BodyBytes - count) throw new InvalidDataException();
        int needed = count + bytes.Length;
        if (needed > storage.Length)
        {
            // For a known length allocate once, but never reserve a huge body
            // on the strength of a header and one byte. Larger bodies grow
            // with actual input. Chunked bodies have no trusted final size.
            int capacity = Math.Max(needed, Math.Max(Limits.ReadBufferBytes, storage.Length * 2));
            bool own = fixedLength >= needed && fixedLength <= capacity;
            byte[] next = own ? GC.AllocateUninitializedArray<byte>(fixedLength)
                              : ArrayPool<byte>.Shared.Rent(capacity);
            storage.AsSpan(0, count).CopyTo(next);
            if (pooled) ArrayPool<byte>.Shared.Return(storage, clearArray: true);
            storage = next;
            pooled = !own;
        }
        bytes.CopyTo(storage.AsSpan(count));
        count = needed;
    }

    public void Dispose()
    {
        if (pooled) ArrayPool<byte>.Shared.Return(storage, clearArray: true);
        storage = [];
        count = 0;
        pooled = false;
    }
}
