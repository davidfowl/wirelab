using System.Buffers;
using System.Diagnostics.Tracing;

// A pool event's buffer id is a hash code. Count matching events, including
// simultaneous occurrences of the same key. The peer checks the bytes.
sealed class PoolMeter : EventListener
{
    static readonly int Pool = ArrayPool<byte>.Shared.GetHashCode();
    readonly Dictionary<(int Id, int Size), int> active = [];
    long rents, capacity, live, held, repeats;
    bool failed;

    protected override void OnEventSourceCreated(EventSource source)
    {
        if (source.Name == "System.Buffers.ArrayPoolEventSource")
            EnableEvents(source, EventLevel.Verbose);
    }

    protected override void OnEventWritten(EventWrittenEventArgs e)
    {
        if (e.EventId == 0) failed = true;
        if (e.EventName is not ("BufferRented" or "BufferReturned")) return;
        if (e.Payload is not [int id, int size, int pool, ..])
        {
            failed = true;
            return;
        }
        if (pool != Pool || size < 8192) return;
        lock (active)
        {
            var key = (id, size);
            int count = active.GetValueOrDefault(key);
            if (e.EventName == "BufferRented")
            {
                if (count > 0) repeats++;
                active[key] = count + 1;
                rents++;
                capacity += size;
                live += size;
            }
            else
            {
                if (count == 0) failed = true;
                else if (count == 1) active.Remove(key);
                else active[key] = count - 1;
                live -= size;
            }
        }
    }

    public void Sample()
    {
        lock (active) held = live;
    }

    public void Finish()
    {
        Dispose();
        if (failed || live != 0 || active.Count != 0 || rents == 0)
            throw new InvalidDataException("Unbalanced byte array rentals");
        Console.WriteLine($"{rents},{capacity},{held},{repeats}");
    }
}
