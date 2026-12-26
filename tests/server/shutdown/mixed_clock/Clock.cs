// Test assembly only. A fresh process handles one mixed shutdown.
using System;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;

public static class MixedClock
{
    public static string Hold = "none";
    public static long Arm, Armed, CancelCallback;
    static readonly TaskCompletionSource first = new(TaskCreationOptions.RunContinuationsAsynchronously);
    static readonly TaskCompletionSource third = new(TaskCreationOptions.RunContinuationsAsynchronously);
    static readonly Writer[] writers = [new(), new(), new()];

    sealed class Writer
    {
        public long Transport, Returning, Observed, Printing, Printed;
        public bool Sent, Cancelled, Written;
    }

    // Runs after the transport await and before ResponseDeadline.Check.
    public static async ValueTask Transport(int id, bool sent, CancellationToken token)
    {
        var writer = writers[id - 1];
        writer.Transport = Stopwatch.GetTimestamp();
        writer.Sent = sent;
        if ((id == 2 && Hold == "check") || (id == 3 && Hold == "third-check"))
        {
            var cancelled = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            using var registration = token.Register(() => cancelled.TrySetResult());
            await cancelled.Task;
        }
        writer.Cancelled = token.IsCancellationRequested;
        writer.Returning = Stopwatch.GetTimestamp();
    }

    // #235. Force the same first unexpected line after a full third
    // reply, whether Check runs before or after cancellation.
    public static async Task WaitForFirst(CancellationToken token)
    {
        var cancelled = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        using var registration = token.Register(() => cancelled.TrySetResult());
        await cancelled.Task;
        await first.Task;
    }

    public static async Task Report(int id, bool written)
    {
        var writer = writers[id - 1];
        writer.Observed = Stopwatch.GetTimestamp();
        writer.Written = written;
        // "last" orders 3 behind the paused writer, as seen under build load.
        // "third-check" leaves 2 alone so reader 3 can resume, and holds
        // the paused writer's report until the cancelled write 3 reports.
        // The writer 2 controls order both competing reports behind 3.
        if (Hold is "last" or "third-before" or "third-after") { if (id == 3) await first.Task; }
        else if (Hold == "third-check") { if (id == 1) await third.Task; }
        else if (Hold != "none" && id != 3) await third.Task;
        writer.Printing = Stopwatch.GetTimestamp();
        Console.WriteLine($"{(written ? "written" : "interrupted")} {id}");
        writer.Printed = Stopwatch.GetTimestamp();
        if (id == 1) first.SetResult();
        if (id == 3) third.SetResult();
    }

    // Emit after all three report tasks join. Avoid a log write per event.
    public static void Dump()
    {
        Console.Error.WriteLine($"clock frequency={Stopwatch.Frequency} arm={Arm} armed={Armed} callback={Volatile.Read(ref CancelCallback)}");
        foreach (var w in writers)
            Console.Error.WriteLine($"writer transport={w.Transport} sent={(w.Sent ? 1 : 0)} returning={w.Returning} cancelled={(w.Cancelled ? 1 : 0)} observed={w.Observed} written={(w.Written ? 1 : 0)} printing={w.Printing} printed={w.Printed}");
    }
}
