using System.Diagnostics;
using System.Text.Json;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

if (args is ["check"] or ["sample"])
{
    using var process = Process.GetCurrentProcess();
    foreach (var name in ErrorWrites.Cases)
    {
        using var stream = new Exchange(name);
        if (args[0] == "check")
        {
            stream.Run();
            await stream.CheckDelayedAsync().WaitAsync(TimeSpan.FromSeconds(10));
            Console.WriteLine($"Verified inline and delayed {name}");
            continue;
        }

        // Separate from BenchmarkDotNet. One connection per operation.
        const int count = 16384;
        for (int i = 0; i < count / 4; i++) stream.Run();
        var cpu = process.TotalProcessorTime;
        long start = Stopwatch.GetTimestamp();
        long allocated = GC.GetAllocatedBytesForCurrentThread();
        for (int i = 0; i < count; i++) stream.Run();
        long bytes = GC.GetAllocatedBytesForCurrentThread() - allocated;
        var elapsed = Stopwatch.GetElapsedTime(start);
        cpu = process.TotalProcessorTime - cpu;
        process.Refresh();
        Console.WriteLine(JsonSerializer.Serialize(new
        {
            name, count, bytes, cpuTicks = cpu.Ticks, elapsedTicks = elapsed.Ticks,
            peakBytes = process.PeakWorkingSet64
        }));
    }
    return 0;
}

var reports = BenchmarkSwitcher.FromAssembly(typeof(ErrorWrites).Assembly).Run(args);
return reports.Sum(s => s.Reports.Length) != ErrorWrites.Cases.Length ||
    reports.Any(s => s.HasCriticalValidationErrors || s.Reports.Any(r => !r.Success)) ? 1 : 0;

[MemoryDiagnoser]
public class ErrorWrites
{
    public static string[] Cases => ["success", "handler", "hints", "staged", "rejection", "get505", "head505"];

    [ParamsSource(nameof(Cases))]
    public string Scenario { get; set; } = null!;

    Exchange stream = null!;

    [GlobalSetup]
    public void Setup()
    {
        stream = new Exchange(Scenario);
        stream.Run();
    }

    [Benchmark]
    public void Serve() => stream.Run();

    [GlobalCleanup]
    public void Cleanup() => stream.Dispose();
}
