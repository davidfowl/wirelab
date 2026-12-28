using Microsoft.Diagnostics.Runtime;

// Check each server-owned receive separately. Nothing that identifies
// the object, connection, stream or request leaves the heap reader.
internal static class Waits
{
    public static object Count(ClrHeap heap)
    {
        HashSet<ulong> sockets = [], slots = [];
        int empty = 0, positiveIdle = 0, partial = 0;
        foreach (var wire in heap.EnumerateObjects())
        {
            if (wire.Type?.Name != "Wire") continue;
            var stream = wire.EnumerateReferences().Single(o => o.Type?.Name == "WatchedStream");
            var slot = wire.ReadObjectField("idleSlot");
            var socket = stream.ReadObjectField("Socket");
            var reader = stream.ReadObjectField("Reader");
            var destination = reader.ReadValueTypeField("destination");
            var buffer = destination.ReadObjectField("_object");
            var length = destination.ReadField<int>("_length");
            if (socket.IsNull || !sockets.Add(socket.Address) || !slots.Add(slot.Address) ||
                slot.ReadObjectField("Peer").Address != socket.Address ||
                reader.ReadObjectField("Stream").Address != stream.Address ||
                reader.ReadField<int>("state") != 2 ||
                stream.ReadObjectField("Writer").ReadField<int>("state") is not (0 or 1))
                throw new InvalidDataException("Expected a distinct pending receive");

            bool idle = slot.ReadField<long>("since") >= 0;
            bool active = wire.ReadField<bool>("active");
            if (idle && !active && buffer.IsNull && length == 0) empty++;
            else if (idle && !active && length == 8192 && !buffer.IsNull &&
                     buffer.Address == wire.ReadObjectField("input").Address) positiveIdle++;
            else if (!idle && active && length > 0 && !buffer.IsNull &&
                     buffer.Address == wire.ReadObjectField("input").Address) partial++;
            else throw new InvalidDataException($"Unexpected receive window idle={idle}, active={active}, length={length}, null={buffer.IsNull}");
        }
        return new { empty, positiveIdle, partial };
    }
}
