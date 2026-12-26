// Linux x86-64 test assembly only. Each process has one mixed stop.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

public sealed class WorkerClock
{
    public static readonly WorkerClock Second = new(), Third = new();
    static readonly string delay = Environment.GetEnvironmentVariable("RESET_DELAY") ?? "none";
    [ThreadStatic] static int token;
    static int next;

    [StructLayout(LayoutKind.Sequential)]
    struct Timespec { public long Seconds, Nanoseconds; }

    [DllImport("libc", EntryPoint = "clock_gettime")]
    static extern int ClockGetTime(int clock, out Timespec stamp);

    static long Cpu()
    {
        const int ClockThreadCpuTimeId = 3;
        if (ClockGetTime(ClockThreadCpuTimeId, out var stamp) != 0)
            throw new InvalidOperationException("thread CPU clock unavailable");
        return checked(stamp.Seconds * 1_000_000_000 + stamp.Nanoseconds);
    }

    readonly record struct Sample(int Worker, long Begin, long CpuNs, long Charged,
                                  long Wait, long Slices, long End)
    {
        public override string ToString() =>
            $"worker={Worker} begin={Begin} cpu={CpuNs} charged={Charged} wait={Wait} slices={Slices} end={End}";
    }

    static Sample Read()
    {
        long begin = Stopwatch.GetTimestamp();
        if (token == 0) token = Interlocked.Increment(ref next);
        var fields = File.ReadAllText("/proc/thread-self/schedstat").Split(' ', StringSplitOptions.RemoveEmptyEntries);
        long charged = long.Parse(fields[0]), wait = long.Parse(fields[1]), slices = long.Parse(fields[2]);
        long cpu = Cpu();
        return new(token, begin, cpu, charged, wait, slices, Stopwatch.GetTimestamp());
    }

    Sample check, before, after;
    public static void Prepare() => Read();
    public void Checked() => check = Read();
    public void Before() => before = Read();
    public void After() => after = Read();

    public void Delay()
    {
        if (this != Second || delay == "none") return;
        if (delay == "sleep") Thread.Sleep(20);
        else if (delay == "cpu")
        {
            long start = Cpu();
            while (Cpu() - start < 20_000_000) Thread.SpinWait(100);
        }
        else throw new InvalidOperationException("unknown delay");
    }

    public static void Dump() => File.WriteAllLines(Environment.GetEnvironmentVariable("WORKER_TRACE")!,
        new[] { delay, $"check {Second.check}", $"before {Second.before}", $"after {Second.after}",
                $"check {Third.check}", $"before {Third.before}", $"after {Third.after}" });
}
