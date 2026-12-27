using System;
using System.Buffers;
using Http11;

// Read memory that rents its array when the reader first touches it. On Linux
// a socket read does that once bytes are here, so a request that waits for its
// reply holds no buffer (#331). A reader that touches it sooner only rents sooner.
// One read at a time may use this. Its owner takes the array when it completes.
sealed class LateBuffer : MemoryManager<byte>
{
    byte[] array = [];

    byte[] Rented => array.Length != 0 ? array : array = ArrayPool<byte>.Shared.Rent(Limits.ReadBufferBytes);

    public override Memory<byte> Memory => CreateMemory(Limits.ReadBufferBytes);
    public override Span<byte> GetSpan() => Rented.AsSpan(0, Limits.ReadBufferBytes);

    protected override bool TryGetArray(out ArraySegment<byte> segment)
    {
        segment = new(Rented, 0, Limits.ReadBufferBytes);
        return true;
    }

    // The handle pins the array and frees itself.
    public override MemoryHandle Pin(int elementIndex = 0) =>
        Rented.AsMemory(0, Limits.ReadBufferBytes)[elementIndex..].Pin();
    public override void Unpin() { }

    // Empty if no reader touched the memory.
    public byte[] Take()
    {
        var taken = array;
        array = [];
        return taken;
    }

    protected override void Dispose(bool disposing) { }
}
