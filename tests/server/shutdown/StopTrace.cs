// Compiled only into the temporary copy of Http11. One process per trial.
using System;
using System.Diagnostics;
using System.Threading;

public static class StopTrace
{
    public static int GraceMs, DelayMs;
    public static long Received, Arm, Armed, CancelCallback, WriteObserved, Joined, Returned;

    public static void BeforeReport()
    {
        long ready = Stopwatch.GetTimestamp();
        if (DelayMs != 0) Thread.Sleep(DelayMs);
        long reporting = Stopwatch.GetTimestamp();
        // Keep console I/O out of the cancellation and transport callbacks.
        Console.Error.WriteLine($"stop128 frequency={Stopwatch.Frequency} grace={GraceMs} " +
            $"received={Received} arm={Arm} armed={Armed} cancel_callback={CancelCallback} " +
            $"write_observed={WriteObserved} joined={Joined} returned={Returned} " +
            $"ready={ready} reporting={reporting}");
    }
}
