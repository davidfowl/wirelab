// Bytes the server allocates for each GET, and samples of their types. See README.md.
using Http11;
int port = int.Parse(args[1]);
var options = new ServerOptions { Port = port, MaxConnections = 1200 };
byte[] body = [0, 1, 2];
Ticks? ticks = null; long start = 0;
HttpResponse Handle(string target)
{
    if (target == "/mark") { ticks = new(); start = GC.GetTotalAllocatedBytes(true); return new(200, body); }
    if (target.StartsWith("/end"))
    {
        double n = double.Parse(target[4..]), total = (GC.GetTotalAllocatedBytes(true) - start) / n;
        ticks!.Stop(); long all = ticks.Seen.Values.Sum();
        Console.WriteLine($"{args[0]}: {total:F0} bytes per request, {all} samples");
        foreach (var (name, c) in ticks.Seen.OrderByDescending(x => x.Value).Take(18)) Console.WriteLine($"{total * c / all,7:F0} {name}");
        return new(200, body);
    }
    return new(200, body);
}
if (args[0] == "full") await HttpServer.ListenAsync(options, (r, _) => ValueTask.FromResult(Handle(r.Target)));
else await HttpServer.ListenProjectedAsync(options, HeaderProjection.None, (r, _) => ValueTask.FromResult(Handle(r.Target)));
sealed class Ticks : System.Diagnostics.Tracing.EventListener
{
    public readonly System.Collections.Concurrent.ConcurrentDictionary<string, long> Seen = new();
    volatile bool stopped;
    protected override void OnEventSourceCreated(System.Diagnostics.Tracing.EventSource source)
    {
        if (source.Name == "Microsoft-Windows-DotNETRuntime") EnableEvents(source, System.Diagnostics.Tracing.EventLevel.Verbose, (System.Diagnostics.Tracing.EventKeywords)1);
    }
    protected override void OnEventWritten(System.Diagnostics.Tracing.EventWrittenEventArgs e)
    {
        if (stopped || e.EventName is not { } n || !n.StartsWith("GCAllocationTick")) return;
        Seen.AddOrUpdate(((string)e.Payload![5]!) + " " + e.Payload[8], 1, (_, c) => c + 1);
    }
    public void Stop() => stopped = true;
}
