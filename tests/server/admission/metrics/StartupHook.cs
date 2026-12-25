using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Net.Sockets;
using System.Threading;

// #120. A dedicated thread takes both snapshots even when the pool is
// unavailable. No application code or request handling is instrumented.
internal static class StartupHook
{
    public static void Initialize()
    {
        if (!OperatingSystem.IsLinux() || Stopwatch.Frequency != 1_000_000_000)
            throw new PlatformNotSupportedException("Expected Linux monotonic nanoseconds");
        var address = Environment.GetEnvironmentVariable("HTTP11_METER");
        var listener = new Socket(AddressFamily.Unix, SocketType.Stream, ProtocolType.Unspecified);
        listener.Bind(new UnixDomainSocketEndPoint($"\0{address}-{Environment.ProcessId}"));
        listener.Listen(1);
        new Thread(() => Observe(listener)) { IsBackground = true, Name = "HTTP11 meter" }.Start();
    }

    // Reuse one marker. When a previous callback is late, do not add more
    // work. Report any outstanding delay separately as a lower bound.
    sealed class Marker : IThreadPoolWorkItem
    {
        long queued, total, longest, count;

        public void Post()
        {
            lock (this)
            {
                if (queued != 0) return;
                queued = Stopwatch.GetTimestamp();
                ThreadPool.UnsafeQueueUserWorkItem(this, preferLocal: false);
            }
        }

        public void Execute()
        {
            lock (this)
            {
                long delay = Stopwatch.GetTimestamp() - queued;
                longest = Math.Max(longest, delay);
                total += delay;
                count++;
                queued = 0;
            }
        }

        public void Snapshot(Process process, Span<long> packet)
        {
            lock (this)
            {
                process.Refresh();
                packet[1] = process.TotalProcessorTime.Ticks * 100;
                packet[2] = GC.GetTotalAllocatedBytes(precise: true);
                packet[0] = Stopwatch.GetTimestamp();
                packet[3] = count;
                packet[4] = longest;
                packet[5] = total;
                packet[6] = queued == 0 ? 0 : packet[0] - queued;
            }
        }
    }

    static void Observe(Socket listener)
    {
        using var peer = listener.Accept();
        listener.Dispose();
        using var stream = new NetworkStream(peer);
        using var process = Process.GetCurrentProcess();
        var marker = new Marker();
        Span<long> packet = stackalloc long[7];
        Span<byte> request = stackalloc byte[1];
        // Warm-up, beginning and end. Send fixed-width counters to avoid
        // allocating a formatted response inside the measured interval.
        for (int i = 0; i < 3 && stream.Read(request) == 1; i++)
        {
            marker.Snapshot(process, packet);
            stream.Write(MemoryMarshal.AsBytes(packet));
            if (i == 1)
            {
                while (!peer.Poll(25_000, SelectMode.SelectRead)) marker.Post();
            }
        }
        // Stay visible to schedstat until the controller closes its socket.
        if (stream.Read(request) != 0) throw new InvalidOperationException("Extra sample request");
    }
}
