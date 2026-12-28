using Microsoft.Diagnostics.Runtime;

// A snapshot can contain unreachable objects, cached operations and closed
// sockets. Count shallow sizes only. No object identity leaves the reader.
internal static class Census
{
    internal static object Count(ClrHeap heap)
    {
        if (!heap.CanWalkHeap) throw new InvalidDataException("Cannot walk managed heap");
        var groups = new SortedDictionary<string, (int Count, ulong Bytes)>(StringComparer.Ordinal);
        foreach (var item in heap.EnumerateObjects())
        {
            if (!item.IsValid) throw new InvalidDataException("Incomplete heap");
            if (item.IsFree) continue;
            var key = Group(item);
            var (count, bytes) = groups.GetValueOrDefault(key);
            groups[key] = (checked(count + 1), checked(bytes + item.Size));
        }
        return groups.ToDictionary(g => g.Key, g => new { count = g.Value.Count, bytes = g.Value.Bytes });
    }

    static string Group(ClrObject item) => item.Type?.Name switch
    {
        "System.Byte[]" => "arrays",
        _ when item.IsArray => "other",
        "Wire" => "wire",
        "IdleSlots+Slot" => "slots",
        // The per-slot closure containing Serve in the 3623a499 Release build.
        "Wire+<>c__DisplayClass96_1" => "slotClosures",
        "WatchedStream" or "WatchedStream+ReadSide" or "WatchedStream+WriteSide" => "streams",
        "System.Net.Sockets.Socket" or "System.Net.Sockets.SafeSocketHandle" or
        "System.Net.Sockets.SocketAsyncContext" or "System.Net.IPEndPoint" or "System.Net.IPAddress" => "sockets",
        "System.Net.Sockets.SocketAsyncContext+AcceptOperation" or
        "System.Net.Sockets.Socket+AwaitableSocketAsyncEventArgs" => "acceptObjects",
        "System.Threading.CancellationTokenSource+Registrations" => "registrations",
        "System.Threading.CancellationTokenSource+CallbackNode" => "callbackNodes",
        "System.Threading.CancellationTokenSource" or "System.Threading.TimerQueueTimer" or
        "System.Threading.CancellationTokenRegistration" => "cancellation",
        string n when n.StartsWith("System.Threading.CancellationTokenSource+", StringComparison.Ordinal) => "cancellation",
        "Http11.HttpRequest" => "requests",
        "Http11.HttpResponse" => "responses",
        string n when n.StartsWith("System.Runtime.CompilerServices.AsyncHelpers+", StringComparison.Ordinal) => "asyncHelpers",
        _ when item.Type?.GetFieldByName("ResumeInfo")?.ContainingType.Name ==
            "System.Runtime.CompilerServices.Continuation" => "continuations",
        _ => "other"
    };
}
