// Compiled only into a private copy of the library by probe.py (#114).
using System;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

sealed class AdmissionTrace
{
    static readonly string? Mode = Environment.GetEnvironmentVariable("HTTP11_TRACE_DELAY");
    static readonly int Delay = int.Parse(Environment.GetEnvironmentVariable("HTTP11_TRACE_MS") ?? "0");
    static int delayedWatcher;
    static int scans;
    static readonly TaskCompletionSource secondScan = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly int slot;
    int port;
    bool delayedSlot;
    volatile bool retired;

    internal AdmissionTrace(int index)
    {
        if (!OperatingSystem.IsLinux() || Stopwatch.Frequency != 1_000_000_000)
            throw new PlatformNotSupportedException("The observer uses Linux CLOCK_MONOTONIC in nanoseconds.");
        slot = index;
    }

    // Sample before formatting or waiting for the stderr writer. Different
    // workers can publish their records out of order.
    internal static void Watch(bool queued) =>
        Console.Error.WriteLine($"trace {Stopwatch.GetTimestamp()} {(queued ? "queued" : "poll")} -1 0");

    internal static Task BeforeRetirement() =>
        Mode == "before" && Interlocked.Exchange(ref delayedWatcher, 1) == 0
            ? Task.Delay(Delay) : Task.CompletedTask;

    // #145. In a private build hold closed peers just before handing
    // their slots back. The same queued arrival spans two watcher ticks.
    internal static void Scanned()
    {
        if (Mode != "batch" || ++scans != 2) return;
        Console.Error.WriteLine($"trace {Stopwatch.GetTimestamp()} second_scan -1 0");
        secondScan.SetResult();
    }

    internal Task BeforeRelease() => Mode == "batch" && retired
        ? secondScan.Task.WaitAsync(TimeSpan.FromSeconds(5)) : Task.CompletedTask;

    internal void Accept(Socket peer)
    {
        long at = Stopwatch.GetTimestamp();
        retired = false;
        port = ((IPEndPoint)peer.RemoteEndPoint!).Port;
        Console.Error.WriteLine($"trace {at} accept {slot} {port}");
    }

    internal void Mark(string name) =>
        Console.Error.WriteLine($"trace {Stopwatch.GetTimestamp()} {name} {slot} {port}");

    internal void Retire()
    {
        retired = true;
        Mark("retire");
    }

    internal Task Released()
    {
        Mark("release");
        // Delay each selected worker separately. The startup probe closes
        // voluntarily and must leave the slot available for the initial GETs.
        if (Mode != "after" || !retired || delayedSlot) return Task.CompletedTask;
        delayedSlot = true;
        return Task.Delay(Delay);
    }
}
