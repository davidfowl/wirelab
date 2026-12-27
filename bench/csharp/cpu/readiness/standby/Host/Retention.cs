using System.Runtime;

internal static class Retention
{
    public static void Sample(string phase, bool collect = false)
    {
        if (collect)
        {
            GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true);
            GC.WaitForPendingFinalizers();
            GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true);
        }

        // Managed bytes are a current estimate. Committed, heap and fragmented
        // bytes describe the last completed GC and may predate this phase.
        long allocated = GC.GetTotalAllocatedBytes(true);
        long managed = GC.GetTotalMemory(false);
        var last = GC.GetGCMemoryInfo();
        // Allocation, GC and JIT counters are process totals. JIT bytes count IL.
        int gen0 = GC.CollectionCount(0), gen1 = GC.CollectionCount(1), gen2 = GC.CollectionCount(2);
        long methods = JitInfo.GetCompiledMethodCount();
        long ilBytes = JitInfo.GetCompiledILBytes();

        Console.WriteLine($"memory {phase} {allocated} {managed} {last.TotalCommittedBytes} " +
            $"{last.HeapSizeBytes} {last.FragmentedBytes} {gen0} {gen1} {gen2} {methods} {ilBytes}");
        if (Console.ReadLine() != "seen") throw new InvalidDataException("Expected seen");
    }
}
