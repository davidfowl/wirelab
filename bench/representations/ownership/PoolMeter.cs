using System.Buffers;
using System.Diagnostics.Tracing;

// Only enabled in a separate diagnostic process. Count capacity checked out
// concurrently, including buffers that were already warm in the shared pool.
sealed class PoolMeter : EventListener
{
    static readonly int Pool = ArrayPool<byte>.Shared.GetHashCode();
    readonly Dictionary<int, int> active = [];
    long rents, capacity, live, peak;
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
            if (e.EventName == "BufferRented")
            {
                if (!active.TryAdd(id, size)) failed = true;
                rents++;
                capacity += size;
                live += size;
                peak = Math.Max(peak, live);
            }
            else
            {
                if (!active.Remove(id, out int length) || length != size) failed = true;
                live -= size;
            }
        }
    }

    public void Finish()
    {
        Dispose();
        if (failed || live != 0 || active.Count != 0 || rents == 0)
            throw new InvalidDataException("Unbalanced byte array rentals");
        Console.WriteLine($"{rents},{capacity},{peak}");
    }
}
