using System;
using System.Buffers;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Http11;

// Read memory that has an array only while a reader uses it, so a request that
// waits for its reply holds no buffer (#331). .NET's socket takes a span when a
// read starts and another once bytes are here. A span cannot outlive the call
// that took it. So when the call returns and the read still waits, the array can
// go back, unless another thread has begun or someone keeps the array itself.
// One read at a time may use this. Its owner takes the array when it completes.
sealed class LateBuffer : MemoryManager<byte>
{
    readonly Lock gate = new();
    byte[] array = [];
    int starter; // The thread inside the call that starts the read.
    bool kept;

    public ValueTask<int> ReadAsync(Stream stream, CancellationToken token)
    {
        lock (gate)
        {
            starter = Environment.CurrentManagedThreadId;
            kept = false;
        }
        var read = stream.ReadAsync(Memory, token);
        if (!read.IsCompleted) Wait();
        return read;
    }

    void Wait()
    {
        lock (gate)
        {
            starter = 0;
            if (kept || array.Length == 0) return;
            ArrayPool<byte>.Shared.Return(array, clearArray: true);
            array = [];
        }
    }

    byte[] Rent(bool keep)
    {
        lock (gate)
        {
            if (keep || starter != Environment.CurrentManagedThreadId) kept = true;
            if (array.Length == 0) array = ArrayPool<byte>.Shared.Rent(Limits.ReadBufferBytes);
            return array;
        }
    }

    // Empty if no reader touched the memory. The read has ended.
    public byte[] Take()
    {
        lock (gate)
        {
            var taken = array;
            array = [];
            starter = 0;
            return taken;
        }
    }

    public override Memory<byte> Memory => CreateMemory(Limits.ReadBufferBytes);
    public override Span<byte> GetSpan() => Rent(keep: false).AsSpan(0, Limits.ReadBufferBytes);

    protected override bool TryGetArray(out ArraySegment<byte> segment)
    {
        segment = new(Rent(keep: true), 0, Limits.ReadBufferBytes);
        return true;
    }

    // The handle pins the array and frees itself.
    public override MemoryHandle Pin(int elementIndex = 0) =>
        Rent(keep: true).AsMemory(0, Limits.ReadBufferBytes)[elementIndex..].Pin();
    public override void Unpin() { }

    protected override void Dispose(bool disposing) { }
}
