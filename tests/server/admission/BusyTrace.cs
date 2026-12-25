// Compiled only into the private #115 example. One identity per accepted socket.
using System;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

sealed class BusyTrace(int slot, Socket peer)
{
    static readonly string? Mode = Environment.GetEnvironmentVariable("HTTP11_BUSY_CASE");
    static readonly TimeSpan Guard = TimeSpan.FromSeconds(10);
    readonly int port = ((IPEndPoint)peer.RemoteEndPoint!).Port;
    readonly TaskCompletionSource selected = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly TaskCompletionSource resume = new(TaskCreationOptions.RunContinuationsAsynchronously);
    int gated;

    internal void Log(string name, long value = 0, long extra = 0, long? at = null) =>
        Console.Error.WriteLine($"busy {at ?? Stopwatch.GetTimestamp()} {slot} {port} {name} {value} {extra}");

    internal void Mark(long ns, long stamp)
    {
        Log("idle", stamp, at: ns);
        if (Mode == "stale" && Volatile.Read(ref gated) != 0) selected.TrySetResult();
    }

    internal Task Read(int count)
    {
        Log("read", count);
        if (Mode is not ("race" or "split") || count == 0 || Volatile.Read(ref gated) == 0) return Task.CompletedTask;
        // Bytes returned to user space. The worker has not cleared the mark.
        selected.TrySetResult();
        return resume.Task.WaitAsync(Guard);
    }

    internal void Candidate(long stamp, long scan)
    {
        bool pause = Mode is "stale" or "race" or "split" && Interlocked.Exchange(ref gated, 1) == 0;
        // The watcher has just checked both capacity and the listener queue.
        Log("candidate", stamp, scan);
        if (pause && !selected.Task.Wait(Guard)) throw new TimeoutException("Missing controlled read");
    }

    internal void Resumed()
    {
        Log("resume");
        if (Mode == "split" && resume.Task.IsCompleted) Log("resume_after_cancel");
    }

    internal void Cancelled()
    {
        Log("cancelled");
        resume.TrySetResult();
    }
}
