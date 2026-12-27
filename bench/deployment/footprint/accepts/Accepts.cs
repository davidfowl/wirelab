using Microsoft.Diagnostics.Runtime;

// Private Linux .NET 11 layout. A cached operation can have the same type as
// a pending one. Count the receive queue and its callback targets separately.
internal static class Accepts
{
    const string Operation = "System.Net.Sockets.SocketAsyncContext+AcceptOperation";
    const string EventArgs = "System.Net.Sockets.Socket+AwaitableSocketAsyncEventArgs";
    const string Waiter = "System.Threading.SemaphoreSlim+TaskNode";

    internal static object Count(ClrHeap heap)
    {
        if (!heap.CanWalkHeap) throw new InvalidOperationException("Cannot walk managed heap");
        List<ClrObject> operations = [], args = [], waiters = [];
        HashSet<ulong> queued = [], targets = [], waiting = [];
        foreach (var item in heap.EnumerateObjects())
        {
            if (!item.IsValid) throw new InvalidOperationException("Invalid heap object");
            switch (item.Type?.Name)
            {
                case Operation: operations.Add(item); break;
                case EventArgs: args.Add(item); break;
                case Waiter: waiters.Add(item); break;
                case "System.Net.Sockets.SocketAsyncContext":
                    // The receive queue is a ring. An empty queue has no tail.
                    var tail = item.ReadValueTypeField("_receiveQueue").ReadObjectField("_tail");
                    if (tail.IsNull || tail.Type?.Name != Operation) break; // empty or data socket
                    var op = tail;
                    do
                    {
                        if (op.IsNull || op.Type?.Name != Operation || !queued.Add(op.Address))
                            throw new InvalidOperationException("Unexpected accept queue");
                        var target = op.ReadObjectField("<Callback>k__BackingField").ReadObjectField("_target");
                        if (target.Type?.Name != EventArgs || !targets.Add(target.Address))
                            throw new InvalidOperationException("Unexpected accept callback");
                        op = op.ReadObjectField("Next");
                    } while (op.Address != tail.Address);
                    break;
                case "System.Threading.SemaphoreSlim":
                    for (var node = item.ReadObjectField("m_asyncHead"); !node.IsNull; node = node.ReadObjectField("Next"))
                        if (node.Type?.Name != Waiter || !waiting.Add(node.Address))
                            throw new InvalidOperationException("Unexpected semaphore queue");
                    break;
            }
        }

        static object Group(List<ClrObject> objects, HashSet<ulong> queue)
        {
            ulong bytes = 0, pendingBytes = 0;
            int pending = 0;
            foreach (var item in objects)
            {
                bytes += item.Size;
                if (!queue.Contains(item.Address)) continue;
                pending++;
                pendingBytes += item.Size;
            }
            if (pending != queue.Count) throw new InvalidOperationException("Missing queue object");
            return new { count = objects.Count, bytes, pending, pendingBytes };
        }

        return new { operations = Group(operations, queued), eventArgs = Group(args, targets),
                     waiters = Group(waiters, waiting) };
    }
}
