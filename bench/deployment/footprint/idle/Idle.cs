using Microsoft.Diagnostics.Runtime;

// Linux watched transport at the pinned revision. Keep only counts and
// shallow sizes. Object identities never leave the process.
internal static class Idle
{
    internal static object Count(ClrHeap heap)
    {
        var groups = new SortedDictionary<string, (int Count, ulong Bytes)>();
        HashSet<ulong> slots = [], peers = [], streams = [];
        foreach (var item in heap.EnumerateObjects())
        {
            if (!item.IsValid) throw new InvalidDataException("Incomplete heap");
            if (item.IsFree) continue;
            if (item.Type?.Name == "Wire")
            {
                var slot = item.ReadObjectField("idleSlot");
                var peer = slot.ReadObjectField("Peer");
                var stream = item.EnumerateReferences().Single(o => o.Type?.Name == "WatchedStream");
                var reader = stream.ReadObjectField("Reader");
                var writer = stream.ReadObjectField("Writer");
                var destination = reader.ReadValueTypeField("destination");
                if (slot.Type?.Name != "IdleSlots+Slot" || slot.ReadField<long>("since") < 0 ||
                    peer.Type?.Name != "System.Net.Sockets.Socket" ||
                    stream.ReadObjectField("Socket").Address != peer.Address ||
                    !slots.Add(slot.Address) || !peers.Add(peer.Address) || !streams.Add(stream.Address) ||
                    reader.ReadObjectField("Stream").Address != stream.Address ||
                    writer.ReadObjectField("Stream").Address != stream.Address ||
                    reader.ReadField<int>("state") != 2 || writer.ReadField<int>("state") is not (0 or 1) ||
                    destination.ReadField<int>("_length") != 0 || !destination.ReadObjectField("_object").IsNull)
                    throw new InvalidDataException("Expected a distinct idle peer with an empty read");
            }
            string key = Group(item);
            var (n, bytes) = groups.GetValueOrDefault(key);
            groups[key] = (n + 1, checked(bytes + item.Size));
        }
        return new
        {
            emptyReads = peers.Count,
            groups = groups.ToDictionary(t => t.Key, t => new { count = t.Value.Count, bytes = t.Value.Bytes })
        };
    }

    static string Group(ClrObject item) => item.Type?.Name switch
    {
        "Wire" => "wire",
        "IdleSlots+Slot" => "slots",
        "Wire+<>c__DisplayClass90_1" => "slotClosures",
        "WatchedStream" or "WatchedStream+ReadSide" or "WatchedStream+WriteSide" => "streams",
        "System.Net.Sockets.Socket" or "System.Net.Sockets.SafeSocketHandle" or
        "System.Net.Sockets.SocketAsyncContext" or "System.Net.IPEndPoint" or "System.Net.IPAddress" => "sockets",
        "System.Net.Sockets.SocketAsyncContext+AcceptOperation" or
        "System.Net.Sockets.Socket+AwaitableSocketAsyncEventArgs" => "acceptObjects",
        "System.Threading.CancellationTokenSource" or "System.Threading.CancellationTokenSource+CallbackNode" or
        "System.Threading.CancellationTokenSource+Registrations" or
        "System.Threading.CancellationTokenSource+Linked1CancellationTokenSource" or
        "System.Threading.TimerQueueTimer" => "cancellation",
        "System.Byte[]" => "arrays",
        "System.Runtime.CompilerServices.AsyncHelpers+ValueTaskSourceContinuation" or
        "System.Runtime.CompilerServices.AsyncHelpers+RuntimeAsyncTask<System.Threading.Tasks.VoidTaskResult>" => "asyncHelpers",
        _ when item.Type?.GetFieldByName("ResumeInfo")?.ContainingType.Name ==
            "System.Runtime.CompilerServices.Continuation" => "continuations",
        _ => "other"
    };
}
