using System;
using System.Diagnostics;
using System.IO;
using System.Threading;

// One /pull and one stop per process. The two idle peers share neither timer
// nor trace. The failed marker includes the retry check, not the log write.
public static class ReadTrace
{
    static string path = "";
    static TimeSpan interval;
    static long bodyStart, arm, armed, reading, stopping, progress, caught;

    public static void Configure(string log, int timerMs)
    {
        if (!OperatingSystem.IsLinux() || Stopwatch.Frequency != 1_000_000_000)
            throw new PlatformNotSupportedException("Need Linux monotonic nanoseconds");
        if (timerMs is not (750 or 1000)) throw new ArgumentOutOfRangeException(nameof(timerMs));
        path = log;
        interval = TimeSpan.FromMilliseconds(timerMs);
    }

    public static void Arm(CancellationTokenSource timer, TimeProvider clock, long start, TimeSpan limit)
    {
        if (clock != TimeProvider.System || limit != TimeSpan.FromSeconds(1))
            throw new InvalidOperationException("Expected the system clock and a one-second body budget");
        if (Interlocked.CompareExchange(ref bodyStart, start, 0) != 0)
            throw new InvalidOperationException("Expected exactly one active pull");
        arm = Stopwatch.GetTimestamp();
        timer.CancelAfter(interval);
        armed = Stopwatch.GetTimestamp();
    }

    public static void Reading() => reading = Stopwatch.GetTimestamp();
    public static void Stopping() => Volatile.Write(ref stopping, Stopwatch.GetTimestamp());
    public static void Progress() => progress = Stopwatch.GetTimestamp();
    public static void Caught() => caught = Stopwatch.GetTimestamp();

    public static void Published()
    {
        long published = Stopwatch.GetTimestamp();
        // An immediate driver exit may kill the process here. Only expose a
        // complete timestamp, and leave the primary pre-signal log intact.
        File.WriteAllText(path + ".pending", published.ToString(System.Globalization.CultureInfo.InvariantCulture));
        File.Move(path + ".pending", path + ".published");
    }

    public static void Failed()
    {
        // Publish the complete record before stdout allows the driver to exit.
        var row = FormattableString.Invariant($"{{\"body_start\":{bodyStart},\"arm\":{arm},\"armed\":{armed},\"reading\":{reading},\"stopping\":{Volatile.Read(ref stopping)},\"caught\":{caught}");
        if (progress != 0) row += FormattableString.Invariant($",\"progress\":{progress}");
        File.WriteAllText(path, row + FormattableString.Invariant($",\"failed\":{Stopwatch.GetTimestamp()}}}\n"));
    }
}
