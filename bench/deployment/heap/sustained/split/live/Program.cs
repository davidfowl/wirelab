using Graphs;
using System.Text.Json;

// GCHeapDump comes from the pinned diagnostic tool. Use node sizes, not
// the representative size of a type in the heapstat command. Never emit
// object addresses, type strings from the dump, or environment metadata.
if (args.Length != 1) throw new ArgumentException("Expected a private .gcdump file");
var dump = new GCHeapDump(args[0]);
var graph = dump.MemoryGraph;
if (!dump.Is64Bit || dump.AverageSizeMultiplier != 1 || dump.AverageCountMultiplier != 1)
    throw new InvalidDataException("Expected an unsampled 64-bit graph");
var node = graph.AllocNodeStorage();
var type = graph.AllocTypeNodeStorage();
var groups = new SortedDictionary<string, Totals>();
var continuations = new SortedDictionary<int, int>();
for (NodeIndex i = 0; i < graph.NodeIndexLimit; i++)
{
    var item = graph.GetNode(i, node);
    string name = item.GetType(type).Name;
    int size = item.Size;
    string group = name switch
    {
        "System.Runtime.CompilerServices.Continuation" => "continuations",
        "RuntimeAsyncTask<System.Threading.Tasks.VoidTaskResult>" or "ValueTaskSourceContinuation"
            or "System.Runtime.CompilerServices.RuntimeAsyncTaskContinuation" => "otherAsync",
        "Wire" => "wire",
        "WatchedStream" or "ReadSide" or "WriteSide" => "transport",
        "System.Net.Sockets.Socket" or "System.Net.Sockets.SafeSocketHandle"
            or "System.Net.Sockets.SocketAsyncContext" or "System.Net.IPAddress"
            or "System.Net.IPEndPoint" => "sockets",
        "CallbackNode" or "Registrations" or "System.Threading.TimerQueueTimer"
            or "Linked1CancellationTokenSource" or "System.Threading.CancellationTokenSource" => "cancellation",
        "Slot" => "slots",
        "AwaitableSocketAsyncEventArgs" or "AcceptOperation" => "accept",
        "System.Byte[] (Bytes > 1K)" when size == 8216 => "arrays8216",
        "System.Byte[] (Bytes > 1K)" => "otherInBucket",
        "Http11.HttpRequest" or "Http11.HttpResponse" => "messages",
        _ => "other"
    };
    if (group == "continuations")
        continuations[size] = continuations.GetValueOrDefault(size) + 1;
    if (!groups.TryGetValue(group, out var totals)) groups[group] = totals = new Totals();
    totals.Count++;
    totals.Bytes += size;
}
if (groups.Values.Sum(t => t.Bytes) != graph.TotalSize || groups.Values.Sum(t => t.Count) != graph.NodeCount)
    throw new InvalidDataException("Unreconciled graph");
Console.WriteLine(JsonSerializer.Serialize(new { bytes = graph.TotalSize, nodes = graph.NodeCount,
                                                groups, continuations }));

sealed class Totals
{
    public long Count { get; set; }
    public long Bytes { get; set; }
}
