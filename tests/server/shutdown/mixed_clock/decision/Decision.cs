// #235. Test copy only. A fresh process handles one three-writer stop.
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

public sealed class Decision
{
    public static readonly Decision Second = new(), Third = new();
    static readonly TaskCompletionSource sampled = new(TaskCreationOptions.RunContinuationsAsynchronously);
    Task? task;
    long checking, checkedAt, sampleStart, sampleEnd;
    TaskStatus status;
    bool passed, cancelledAtCheck;

    public void Track(Task pending) => Volatile.Write(ref task, pending);

    // Two successive observations, not an atomic snapshot. Neither locates
    // the instant when the linked token reached an individual writer.
    public static void Sample()
    {
        Second.Observe();
        Third.Observe();
        sampled.SetResult();
    }

    void Observe()
    {
        var pending = Volatile.Read(ref task)!;
        sampleStart = Stopwatch.GetTimestamp();
        status = pending.Status;
        sampleEnd = Stopwatch.GetTimestamp();
    }

    public static Task Sampled => sampled.Task;
    public void Enter(CancellationToken token)
    {
        checking = Stopwatch.GetTimestamp();
        cancelledAtCheck = token.IsCancellationRequested;
    }

    public void Leave(bool success)
    {
        checkedAt = Stopwatch.GetTimestamp();
        passed = success;
    }

    // Release has already happened under the writer lock. The test
    // observer acknowledges the first report only after it sees EOF 2.
    long released, acknowledged;
    TaskStatus atReceipt;

    public async Task AfterRelease()
    {
        released = Stopwatch.GetTimestamp();
        var ack = Environment.GetEnvironmentVariable("DECISION_TRACE") + ".ack";
        while (!File.Exists(ack)) await Task.Delay(1);
        acknowledged = Stopwatch.GetTimestamp();
        atReceipt = Volatile.Read(ref task)!.Status;
    }

    string Result(int id)
    {
        if (!Sampled.IsCompletedSuccessfully || task is null)
            throw new InvalidOperationException("Missing callback or write task");
        return $"writer{id} cancelledAtCheck={(cancelledAtCheck ? 1 : 0)} " +
            $"checking={checking} checked={checkedAt} passed={(passed ? 1 : 0)} " +
            $"start={sampleStart} end={sampleEnd} status={(int)status} final={(int)task.Status} " +
            $"released={released} acknowledged={acknowledged} receipt={(int)atReceipt}";
    }

    // Emit after all three reports join, before publishing the stop line.
    public static void Dump() => File.WriteAllLines(Environment.GetEnvironmentVariable("DECISION_TRACE")!,
        new[] { Second.Result(2), Third.Result(3) });
}
