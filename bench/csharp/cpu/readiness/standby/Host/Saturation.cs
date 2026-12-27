using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using Http11;

static class Saturation
{
    public static void Run(bool demand, int rounds, string? retention = null)
    {
        Serve(demand, rounds, retention);
        if (retention != null)
        {
            Retention.Sample("disposed");
            Retention.Sample("collected", collect: true);
        }
        Console.WriteLine("done");
    }

    static void Serve(bool demand, int rounds, string? retention)
    {
        const int capacity = 32, warm = capacity + 16 + 1, probes = 256;
        if (Thread.CurrentThread.IsThreadPoolThread || Stopwatch.Frequency != 1_000_000_000)
            throw new InvalidOperationException("Expected an independent driver and nanosecond clock");

        int waves = retention == null ? 1 : 4;
        using var process = Process.GetCurrentProcess();
        using var app = new BlockingApplication(capacity, demand);
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        using var stop = new CancellationTokenSource();
        var watchdog = TimeSpan.FromSeconds(15);
        var metrics = new ServerMetrics();
        int errors = 0;
        long snapshotBytes = 0;
        var options = new ServerOptions { Metrics = metrics, ConnectionError = _ => Interlocked.Increment(ref errors) };
        // The owners and controller each send one warmup plus one request per round.
        if (rounds < 1 || rounds >= options.MaxRequests)
            throw new ArgumentOutOfRangeException(nameof(rounds));
        listener.Start();
        var serving = HttpServer.ListenGracefullyAsync(listener.Server, options, app.Handle, stop.Token);
        try
        {
            Console.WriteLine(((IPEndPoint)listener.LocalEndpoint).Port);
            if (retention != null) Retention.Sample("listening");
            for (int wave = 0; wave < waves; wave++)
            {
                ServeWave();
                if (retention == null) continue;
                Command("closed");
                Console.WriteLine($"observer {snapshotBytes}");
                Retention.Sample("closed");
                Thread.Sleep(TimeSpan.FromSeconds(2));
                Retention.Sample("quiet");
                if (retention == "forced") Retention.Sample("forced", collect: true);
            }
            Command("stop");
        }
        finally
        {
            app.Release();
            stop.Cancel();
            if (serving.WaitAsync(watchdog).GetAwaiter().GetResult() != ShutdownResult.Drained || errors != 0)
                throw new InvalidOperationException("Listener failed to drain");
        }

        int expected = waves * (warm + rounds * (capacity + probes + 1));
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            if (metrics[outcome] != (outcome == ExchangeOutcome.Completed ? expected : 0))
                throw new InvalidOperationException($"Unexpected {outcome} count {metrics[outcome]}");
        if (retention != null) Retention.Sample("drained");

        void ServeWave()
        {
            snapshotBytes = 0;
            Command("begin");
            Snapshot();
            for (int i = 0; i < rounds; i++)
            {
                Command("run");
                app.Reset();
                long allocated = GC.GetTotalAllocatedBytes(true);
                var cpu = process.TotalProcessorTime;
                Console.WriteLine("run");

                Command("arm");
                using (var timeout = new CancellationTokenSource(watchdog))
                    app.WaitUntilFullAsync(timeout.Token).GetAwaiter().GetResult();
                if (app.Started != capacity || app.Released)
                    throw new InvalidOperationException("Expected all workers occupied");
                Console.WriteLine($"ready {Stopwatch.GetTimestamp()}");

                // The client releases the workers through HTTP and checks every reply.
                Command("next");
                if (!app.Released) throw new InvalidOperationException("Missing HTTP release");
                long bytes = GC.GetTotalAllocatedBytes(true) - allocated;
                process.Refresh();
                long ticks = (process.TotalProcessorTime - cpu).Ticks;
                Console.WriteLine($"cost {ticks * 100} {bytes}");
                Snapshot();
            }
        }

        void Snapshot()
        {
            long before = GC.GetAllocatedBytesForCurrentThread();
            if (retention == "external")
                Console.WriteLine($"workers {app.Started}");
            else
            {
                process.Refresh();
                Console.WriteLine($"sample {app.Started} {process.WorkingSet64} {process.Threads.Count}");
            }
            snapshotBytes += GC.GetAllocatedBytesForCurrentThread() - before;
        }
    }

    static void Command(string word)
    {
        if (Console.ReadLine() != word) throw new InvalidDataException($"Expected {word}");
    }
}
