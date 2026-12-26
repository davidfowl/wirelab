// Test copy only. Two observed writers, one stop per process.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime;
using System.Threading;
using System.Threading.Tasks;

public sealed class Completion
{
    static readonly Completion second = new(), third = new();
    public static Completion? For(int id) => id switch { 2 => second, 3 => third, _ => null };
    Task? task;
    long resetStart, resetEnd, clearing, outside, sampled, disposing, disposed;
    TaskStatus atExit, atDispose;

    public void Track(Task pending) => Volatile.Write(ref task, pending);
    TaskStatus Status => Volatile.Read(ref task)!.Status;
    public void ResetStart() => resetStart = Stopwatch.GetTimestamp();
    public void ResetEnd() => resetEnd = Stopwatch.GetTimestamp();
    public void Clearing() => clearing = Stopwatch.GetTimestamp();

    // The pooled ValueTask cannot have completed yet. The producer
    // waiting on a drain may already be disposing on another thread.
    public void Outside()
    {
        outside = Stopwatch.GetTimestamp();
        atExit = Status;
        sampled = Stopwatch.GetTimestamp();
    }

    public void Disposing()
    {
        disposing = Stopwatch.GetTimestamp();
        atDispose = Status;
    }
    public void Disposed() => disposed = Stopwatch.GetTimestamp();

    string Result(int id) =>
        $"writer{id} resetStart={resetStart} resetEnd={resetEnd} clearing={clearing} " +
        $"outside={outside} atExit={(int)atExit} sampled={sampled} " +
        $"disposing={disposing} atDispose={(int)atDispose} disposed={disposed}";

    // Both producer cleanup and adapter reports have joined.
    public static void Dump() => File.WriteAllLines(Environment.GetEnvironmentVariable("LEASE_TRACE")!,
        new[] { $"gc server={(GCSettings.IsServerGC ? 1 : 0)}", second.Result(2), third.Result(3) });
}
