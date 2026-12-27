
file static class Meter
{
    static int calls;
    static long start;
    static int g0, g1, g2;

    public static void Visit()
    {
        int current = System.Threading.Interlocked.Increment(ref calls);
        if (current == 1025)
        {
            g0 = GC.CollectionCount(0);
            g1 = GC.CollectionCount(1);
            g2 = GC.CollectionCount(2);
            start = GC.GetTotalAllocatedBytes(true);
        }
        // After all measured replies have arrived, a final GET reaches this point.
        if (current != 7169) return;
        long allocated = GC.GetTotalAllocatedBytes(true) - start;
        int n0 = GC.CollectionCount(0) - g0;
        int n1 = GC.CollectionCount(1) - g1;
        int n2 = GC.CollectionCount(2) - g2;
        GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true, compacting: true);
        var info = GC.GetGCMemoryInfo(GCKind.FullBlocking);
        Console.Error.WriteLine($"{allocated},{n0},{n1},{n2},{info.HeapSizeBytes},{info.FragmentedBytes},{info.TotalCommittedBytes}");
    }
}
