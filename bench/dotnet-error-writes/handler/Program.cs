using System.Diagnostics;
using System.Runtime;
using System.Text.Json;
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;

if (args is ["sample"])
{
    using var process = Process.GetCurrentProcess();
    const int warmup = 4096;
    using (var success = new Exchange("success"))
    {
        for (int i = 0; i < warmup; i++) success.Run();
        // Preserve the first JSON serialization before handler warmup (#163).
        Console.WriteLine(JsonSerializer.Serialize(Measure(process, success)));
    }

    using var handler = new Exchange("handler");
    var windows = new Window[4];
    for (int i = 0; i < warmup; i++) handler.Run();
    for (int i = 0; i < windows.Length; i++) windows[i] = Measure(process, handler);
    Console.WriteLine(JsonSerializer.Serialize(windows));
    return 0;
}

if (args is ["check"])
{
    foreach (string name in new[] { "success", "handler", "hints", "staged", "rejection", "get505", "head505" })
    {
        using var stream = new Exchange(name);
        stream.Run();
        await stream.CheckDelayedAsync().WaitAsync(TimeSpan.FromSeconds(10));
        Console.WriteLine($"Verified inline and delayed {name}");
    }
    return 0;
}

var reports = BenchmarkSwitcher.FromAssembly(typeof(ErrorWrites).Assembly).Run(args);
return reports.Sum(s => s.Reports.Length) != 1 ||
    reports.Any(s => s.HasCriticalValidationErrors || s.Reports.Any(r => !r.Success)) ? 1 : 0;

static Window Measure(Process process, Exchange stream)
{
    const int count = 16384;
    long methods = JitInfo.GetCompiledMethodCount();
    long local = JitInfo.GetCompiledMethodCount(currentThread: true);
    TimeSpan compilation = JitInfo.GetCompilationTime();
    int collections = GC.CollectionCount(0);
    var cpu = process.TotalProcessorTime;
    long start = Stopwatch.GetTimestamp();
    long allocated = GC.GetAllocatedBytesForCurrentThread();
    for (int i = 0; i < count; i++) stream.Run();
    long bytes = GC.GetAllocatedBytesForCurrentThread() - allocated;
    var elapsed = Stopwatch.GetElapsedTime(start);
    cpu = process.TotalProcessorTime - cpu;
    collections = GC.CollectionCount(0) - collections;
    compilation = JitInfo.GetCompilationTime() - compilation;
    local = JitInfo.GetCompiledMethodCount(currentThread: true) - local;
    methods = JitInfo.GetCompiledMethodCount() - methods;
    process.Refresh();
    return new Window(count, bytes, cpu.Ticks, elapsed.Ticks, process.PeakWorkingSet64,
                      methods, local, compilation.Ticks, collections);
}

readonly record struct Window(int count, long bytes, long cpuTicks, long elapsedTicks,
                              long peakBytes, long methods, long local, long jitTicks, int gen0);

[MemoryDiagnoser]
public class ErrorWrites
{
    [Params("handler")]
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
