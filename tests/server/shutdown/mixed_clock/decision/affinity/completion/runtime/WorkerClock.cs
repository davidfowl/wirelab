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
    static readonly bool cpuOnly = Environment.GetEnvironmentVariable("WORKER_CLOCK") == "cpu";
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
                                  long Wait, long Slices, long End, long CpuBegin, long CpuEnd)
    {
        public override string ToString() =>
            $"worker={Worker} begin={Begin} cpu={CpuNs} " +
            (cpuOnly ? "" : $"charged={Charged} wait={Wait} slices={Slices} ") +
            $"end={End} " +
            $"cpuBegin={CpuBegin} cpuEnd={CpuEnd}";
    }

    // Keep scheduler file I/O outside the pair of CPU reads around reset.
    static Sample Read(bool late = false)
    {
        long begin = Stopwatch.GetTimestamp();
        if (token == 0) token = Interlocked.Increment(ref next);
        long first = 0, cpu = 0, last = 0;
        if (!late)
        {
            first = Stopwatch.GetTimestamp();
            cpu = Cpu();
            last = Stopwatch.GetTimestamp();
        }
        long charged = 0, wait = 0, slices = 0;
        if (!cpuOnly)
        {
            var fields = File.ReadAllText("/proc/thread-self/schedstat").Split(' ', StringSplitOptions.RemoveEmptyEntries);
            charged = long.Parse(fields[0]);
            wait = long.Parse(fields[1]);
            slices = long.Parse(fields[2]);
        }
        if (late)
        {
            first = Stopwatch.GetTimestamp();
            cpu = Cpu();
            last = Stopwatch.GetTimestamp();
        }
        return new(token, begin, cpu, charged, wait, slices, Stopwatch.GetTimestamp(), first, last);
    }

    Sample check, before, after;
    public static void Prepare() => Read();
    public void Checked() => check = Read();
    public void Before() => before = Read(late: true);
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
        new[] { cpuOnly ? "cpu" : "both", delay, $"check {Second.check}", $"before {Second.before}", $"after {Second.after}",
                $"check {Third.check}", $"before {Third.before}", $"after {Third.after}" });
}
