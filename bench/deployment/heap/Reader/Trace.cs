using Microsoft.Diagnostics.Tracing;
using Microsoft.Diagnostics.Tracing.Parsers.Clr;
using System.Text.Json;

if (args.Length == 2 && args[0] == "heap") { Heap.Read(args[1]); return 0; }
if (args.Length == 2 && args[0] == "methods") { Heap.Read(args[1], methods: true); return 0; }
if (args.Length != 1) return 2;
try
{
    using var source = new EventPipeEventSource(args[0]);
    var induced = new long[3];
    var natural = new long[3];
    var sizes = new List<long>();
    var hits = new Dictionary<string, (long ticks, long objectBytes)> { ["bytes"] = default };
    long intervalBytes = 0;
    source.Clr.GCStart += e =>
    {
        bool forced = e.Reason is GCReason.Induced or GCReason.InducedNotForced
            or GCReason.InducedCompacting or GCReason.InducedLowMemory;
        (forced ? induced : natural)[e.Depth]++;
    };
    source.Clr.GCHeapStats += e =>
        sizes.Add(e.GenerationSize0 + e.GenerationSize1 + e.GenerationSize2
            + e.GenerationSize3 + e.GenerationSize4);
    source.Clr.GCAllocationTick += e =>
    {
        // The interval can contain allocations of many types. Only the triggering
        // object's size is attributed to its category.
        intervalBytes += e.AllocationAmount64;
        var category = e.TypeName switch
        {
            "System.Byte[]" => "bytes",
            "System.Char[]" => "chars",
            "System.String" => "string",
            "System.String[]" => "strings",
            "System.Object[]" => "objects",
            "System.Net.Sockets.Socket" => "socket",
            "System.Net.Sockets.SocketAsyncEventArgs" => "socketEvent",
            "System.Threading.CancellationTokenSource" => "cancellation",
            "System.Threading.ExecutionContext" => "context",
            "System.Threading.Tasks.Task" => "task",
            "AwaitableSocketAsyncEventArgs" => "awaitableSocketEvent",
            "Linked1CancellationTokenSource" => "linked1",
            "Linked2CancellationTokenSource" => "linked2",
            "LinkedNCancellationTokenSource" => "linkedN",
            "Http11.HttpRequest" => "httpRequest",
            "Http11.HttpResponse" => "httpResponse",
            "Http11.HttpField[]" => "httpFields",
            null or "" => "unknown",
            _ => "other"
        };
        var prior = hits.GetValueOrDefault(category);
        hits[category] = (prior.ticks + 1, prior.objectBytes + e.ObjectSize);
    };
    if (!source.Process()) return 1;
    Console.WriteLine(JsonSerializer.Serialize(new
    {
        eventsLost = source.EventsLost,
        starts = new { induced, natural },
        heapBytes = new { count = sizes.Count, min = sizes.DefaultIfEmpty().Min(),
            max = sizes.DefaultIfEmpty().Max(), last = sizes.LastOrDefault() },
        intervalBytes,
        samples = hits.OrderByDescending(x => x.Value.ticks).ThenBy(x => x.Key, StringComparer.Ordinal)
            .ToDictionary(x => x.Key, x => new { x.Value.ticks, x.Value.objectBytes })
    }));
    return source.EventsLost == 0 ? 0 : 3;
}
catch (Exception)
{
    // Exceptions from the reader can include paths or raw event payloads.
    return 1;
}
