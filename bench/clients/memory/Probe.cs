using System.Globalization;
using System.Runtime;

static class Probe
{
    // Heap size, fragmentation and committed bytes are a snapshot from the
    // last completed collection. JitInfo counts IL inputs, not native bytes.
    internal static void Pause(string stage)
    {
        long allocated = GC.GetTotalAllocatedBytes(precise: true);
        long managed = GC.GetTotalMemory(forceFullCollection: false);
        var gc = GC.GetGCMemoryInfo();
        Span<char> line = stackalloc char[512];
        if (!line.TryWrite(CultureInfo.InvariantCulture,
            $"{{\"stage\":\"{stage}\",\"allocated_bytes\":{allocated},\"managed_bytes\":{managed}," +
            $"\"gen0\":{GC.CollectionCount(0)},\"gen1\":{GC.CollectionCount(1)},\"gen2\":{GC.CollectionCount(2)}," +
            $"\"gc_index\":{gc.Index},\"heap_bytes\":{gc.HeapSizeBytes},\"fragmented_bytes\":{gc.FragmentedBytes}," +
            $"\"committed_bytes\":{gc.TotalCommittedBytes},\"compacted\":{(gc.Compacted ? 1 : 0)}," +
            $"\"server_gc\":{(GCSettings.IsServerGC ? 1 : 0)},\"jit_methods\":{JitInfo.GetCompiledMethodCount()}," +
            $"\"jit_il_bytes\":{JitInfo.GetCompiledILBytes()}}}", out int written))
            throw new InvalidOperationException("Sample exceeded the output buffer");
        Console.Out.WriteLine(line[..written]);
        Console.Out.Flush();
        if (Console.ReadLine() == null) throw new EndOfStreamException("Missing sample acknowledgement");
    }

    internal static void Finish(Func<int, Task> run)
    {
        Pause("done");
        GCSettings.LargeObjectHeapCompactionMode = GCLargeObjectHeapCompactionMode.CompactOnce;
        GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true, compacting: true);
        Pause("collected");
        // The delegate captures the actual client and survives the final observation.
        GC.KeepAlive(run);
    }
}
