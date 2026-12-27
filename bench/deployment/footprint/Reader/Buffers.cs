using Microsoft.Diagnostics.Runtime;

internal static class Buffers
{
    // Object sizes include headers. A heap walk can see unreachable objects
    // between collections. These are direct references, not a root analysis.
    internal static object Count(ClrHeap heap)
    {
        if (!heap.CanWalkHeap) throw new InvalidOperationException("Cannot walk managed heap");
        ulong managedBytes = 0;
        int wires = 0, sockets = 0;
        Dictionary<ulong, (ulong Size, int Length)> arrays = [];
        HashSet<ulong> pool = [], wire = [];
        foreach (var item in heap.EnumerateObjects())
        {
            if (!item.IsValid) throw new InvalidOperationException("Invalid heap object");
            if (item.IsFree) continue;
            managedBytes = checked(managedBytes + item.Size);
            switch (item.Type?.Name)
            {
                case "System.Byte[]":
                    arrays.Add(item.Address, (item.Size, item.AsArray().Length));
                    break;
                case "System.Net.Sockets.Socket":
                    sockets++;
                    break;
                case "Wire":
                    wires++;
                    wire.Add(item.ReadObjectField("input").Address);
                    wire.Add(item.ReadObjectField("splitLine").Address);
                    wire.Add(item.ReadValueTypeField("output").ReadObjectField("storage").Address);
                    break;
                // .NET 11 stores thread-local arrays directly and shared
                // arrays one level below each partition's backing array.
                case "System.Buffers.SharedArrayPoolThreadLocalArray[]":
                    foreach (var entry in item.EnumerateReferences()) pool.Add(entry.Address);
                    break;
                case "System.Buffers.SharedArrayPoolPartitions+Partition":
                    foreach (var table in item.EnumerateReferences())
                        if (table.IsArray)
                            foreach (var entry in table.EnumerateReferences()) pool.Add(entry.Address);
                    break;
            }
        }

        // A released Wire can still reference the shared empty sentinel.
        wire.Remove(0);
        if (wire.Any(id => !arrays.ContainsKey(id))) throw new InvalidDataException("Missing Wire array");
        wire.RemoveWhere(id => arrays[id].Length == 0);
        pool.IntersectWith(arrays.Keys);
        if (wire.Overlaps(pool)) throw new InvalidOperationException("Ambiguous buffer ownership");

        object Group(IEnumerable<ulong> ids)
        {
            int count = 0, count8192 = 0;
            ulong bytes = 0;
            foreach (var id in ids)
            {
                var array = arrays[id];
                count++;
                bytes += array.Size;
                if (array.Length == 8192) count8192++;
            }
            return new { count, bytes, count8192 };
        }

        return new
        {
            managedBytes, wires, sockets, pool = Group(pool), wire = Group(wire),
            other = Group(arrays.Keys.Where(id => !wire.Contains(id) && !pool.Contains(id)))
        };
    }
}
