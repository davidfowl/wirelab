using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

// Only the disposable task board builds contain these gates. A cohort
// has its own counters. No HTTP request starts until the last observation.
public sealed class ParkControl(int peers, bool steps, bool portable)
{
    sealed class Gate
    {
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly ManualResetEventSlim Full = new();
        internal int Count;
    }

    readonly Gate[] gates = [new(), new(), new(), new(), new()];
    internal static volatile ParkControl? Current;
    internal static bool Staged => Current?.Steps == true;
    bool Steps => steps;

    internal Task Arrive(int phase)
    {
        var gate = gates[phase];
        int n = Interlocked.Increment(ref gate.Count);
        if (n > peers) throw new InvalidOperationException();
        if (n == peers) gate.Full.Set();
        return gate.Release.Task;
    }

    internal void Waiting(bool network)
    {
        if (portable != network) throw new InvalidOperationException();
        _ = Arrive(4);
    }

    static void Sample(string name, int count)
    {
        // This is cumulative allocation, including the diagnostic code.
        long bytes = GC.GetTotalAllocatedBytes(true);
        Console.WriteLine($"{name} {count} {bytes} {GC.CollectionCount(0)} {GC.CollectionCount(1)} {GC.CollectionCount(2)}");
    }

    public static void Run(bool portable)
    {
        while (Console.ReadLine() is { } line)
        {
            if (line.Split(' ') is not ["arm", var count, var mode] || mode is not ("plain" or "steps"))
                throw new InvalidDataException();
            var group = new ParkControl(int.Parse(count), mode == "steps", portable);
            Current = group;
            Sample("armed", Environment.ProcessorCount);
            string[] names = ["accepted", "empty", "admitted", "opened", "parked"];
            for (int i = group.Steps ? 0 : 4; i < names.Length; ++i)
            {
                var gate = group.gates[i];
                if (!gate.Full.Wait(TimeSpan.FromSeconds(8))) throw new TimeoutException(names[i]);
                // Let the last callers unwind. The count records reaching
                // the mark, not a claim of thread pool quiescence.
                Thread.Sleep(10);
                if (i == 4) Current = null;
                Sample(names[i], Volatile.Read(ref gate.Count));
                if (i == 4) break;
                if (Console.ReadLine() != names[i]) throw new InvalidDataException();
                gate.Release.SetResult();
            }
        }
    }
}

sealed partial class Wire
{
    bool observedFirstWait;
}
