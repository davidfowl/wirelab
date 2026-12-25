using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;
using Http11;

var reports = BenchmarkSwitcher.FromAssembly(typeof(ServerBenchmarks).Assembly).Run(args);
return reports.Any(summary => summary.HasCriticalValidationErrors || summary.Reports.Any(r => !r.Success)) ? 1 : 0;

[MemoryDiagnoser]
public class ServerBenchmarks
{
    readonly ServerOptions options = new() { MaxRequests = ScanInput.Batch };
    Exchange stream = null!;
    RequestHandler handler = null!;

    public IEnumerable<string> Cases => ScanInput.Cases(scans: true).Select(input => input.Name);

    [ParamsSource(nameof(Cases))]
    public string Workload { get; set; } = null!;

    [GlobalSetup]
    public void Setup()
    {
        stream = ScanInput.Cases(scans: true).Single(input => input.Name == Workload).Create(measurePhases: false);
        handler = stream.Handle;
        stream.Run(options, handler);
    }

    // One invocation is a keep-alive connection. Report time and managed
    // allocation per completed request, including handler and wire checks.
    [Benchmark(OperationsPerInvoke = ScanInput.Batch)]
    public void ServeConnection() => stream.Run(options, handler);

    [GlobalCleanup]
    public void Cleanup() => stream.Dispose();
}
