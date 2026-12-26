// #235. Test copy only. A fresh process runs exactly one three-writer stop.
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

public static class Decision
{
    static Task? second;
    static readonly TaskCompletionSource sampled = new(TaskCreationOptions.RunContinuationsAsynchronously);
    static long checking, checkedAt, sampleStart, sampleEnd;
    static TaskStatus status;
    static bool passed;

    public static void Track(Task task) => Volatile.Write(ref second, task);

    // The grace callback observes the public Task once. Linked cancellation
    // and the transport continuation need not have run when we get here.
    public static void Sample()
    {
        var task = Volatile.Read(ref second)!;
        sampleStart = Stopwatch.GetTimestamp();
        status = task.Status;
        sampleEnd = Stopwatch.GetTimestamp();
        sampled.SetResult();
    }

    public static Task Sampled => sampled.Task;
    public static void Enter() => checking = Stopwatch.GetTimestamp();

    public static void Leave(bool success)
    {
        checkedAt = Stopwatch.GetTimestamp();
        passed = success;
    }

    // Release has already happened under the writer lock. The test
    // observer acknowledges the first report only after it sees EOF 2.
    static long released, acknowledged;
    static TaskStatus atReceipt;

    public static async Task AfterRelease()
    {
        released = Stopwatch.GetTimestamp();
        var ack = Environment.GetEnvironmentVariable("DECISION_TRACE") + ".ack";
        while (!File.Exists(ack)) await Task.Delay(1);
        acknowledged = Stopwatch.GetTimestamp();
        atReceipt = Volatile.Read(ref second)!.Status;
    }

    // Keep the observer's ordinary stderr format. Emit only after the
    // three reporting tasks join, before the stop line is published.
    public static void Dump()
    {
        if (!Sampled.IsCompletedSuccessfully || second is null)
            throw new InvalidOperationException("Missing callback or write task");
        File.WriteAllText(Environment.GetEnvironmentVariable("DECISION_TRACE")!,
            $"decision checking={checking} checked={checkedAt} passed={(passed ? 1 : 0)} " +
            $"start={sampleStart} end={sampleEnd} status={(int)status} final={(int)second.Status} " +
            $"released={released} acknowledged={acknowledged} receipt={(int)atReceipt}");
    }
}
