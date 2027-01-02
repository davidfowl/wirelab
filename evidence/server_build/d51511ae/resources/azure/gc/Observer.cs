using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Threading;

// Local diagnostic for RC12. The server has no new endpoint and remains byte-identical.
internal static class StartupHook
{
    public static void Initialize()
    {
        new Thread(Watch) { IsBackground = true, Name = "GC sample" }.Start();
    }

    const BindingFlags Hidden = BindingFlags.NonPublic | BindingFlags.Instance;

    static void Watch()
    {
        string path = Environment.GetEnvironmentVariable("OBS_DIR");
        using var input = new StreamReader(path + "/commands");
        using var output = new StreamWriter(path + "/samples") { AutoFlush = true };
        while (input.ReadLine() is string cmd)
        {
            // The driver requests this once, after the final quiet sample.
            if (cmd == "collect") GC.Collect(2, GCCollectionMode.Aggressive, true, true);
            var gc = GC.GetGCMemoryInfo();
            long current = GC.GetTotalMemory(false);
            long stock = 0, rent = 0, ret = 0;
            var pool = Assembly.Load("Http11").GetType("BodyBlocks", true);
            var shared = pool.GetProperty("Shared", BindingFlags.NonPublic | BindingFlags.Static).GetValue(null);
            var shelves = (object[])pool.GetField("shelves", Hidden).GetValue(shared);
            foreach (var shelf in shelves)
            {
                object Field(string name) => shelf.GetType().GetField(name).GetValue(shelf);
                lock (Field("Gate"))
                {
                    rent += (long)Field("Rented");
                    ret += (long)Field("Returned");
                    foreach (var stack in (Stack<byte[]>[])Field("Stocks"))
                        foreach (var arr in stack) stock += arr.Length;
                }
            }

            // GenerationInfo describes the last completed collection.
            var large = gc.GenerationInfo[3];
            output.WriteLine(string.Join(",", cmd, Environment.ProcessorCount, GC.CollectionCount(2), current,
                gc.TotalCommittedBytes, gc.HeapSizeBytes, gc.FragmentedBytes, large.SizeAfterBytes,
                large.FragmentationAfterBytes, stock, rent, ret, GC.GetTotalAllocatedBytes(true), gc.Index));
        }
    }
}
