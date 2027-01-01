using System.Diagnostics.Tracing; using System.Collections.Concurrent; using System.Text.Json;
internal class StartupHook { static Ticks t; public static void Initialize() {
  t = new Ticks(); var path = Environment.GetEnvironmentVariable("ALLOC_OUT");
  var th = new Thread(() => { while (true) { Thread.Sleep(10000); var w = new { total = GC.GetTotalAllocatedBytes(false), events = t.N, seen = t.Seen.ToDictionary(x => x.Key, x => x.Value) }; File.AppendAllText(path, JsonSerializer.Serialize(w) + "\n"); } }) { IsBackground = true }; th.Start(); } }
sealed class Ticks : EventListener {
  public readonly ConcurrentDictionary<string, long> Seen = new(); public long N; static int shown;
  protected override void OnEventSourceCreated(EventSource s) { if (s.Name == "Microsoft-Windows-DotNETRuntime") EnableEvents(s, EventLevel.Verbose, (EventKeywords)1); }
  protected override void OnEventWritten(EventWrittenEventArgs e) {
    if (e.EventName is not { } n || !n.StartsWith("GCAllocationTick")) return;
    if (Interlocked.Exchange(ref shown, 1) == 0) File.WriteAllText(Environment.GetEnvironmentVariable("ALLOC_OUT") + ".fields", string.Join(",", e.PayloadNames) + "\n" + string.Join(",", e.Payload));
    int i = e.PayloadNames.IndexOf("AllocationAmount64"), ty = e.PayloadNames.IndexOf("TypeName"), sz = e.PayloadNames.IndexOf("ObjectSize"), k = e.PayloadNames.IndexOf("AllocationKind");
    N++; long size = sz < 0 ? -1 : Convert.ToInt64(e.Payload[sz]);
    Seen.AddOrUpdate($"{e.Payload[ty]}|{size}|{e.Payload[k]}", Convert.ToInt64(e.Payload[i]), (_, c) => c + Convert.ToInt64(e.Payload[i])); } }
