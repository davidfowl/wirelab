using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.Net;
using System.Runtime.InteropServices;
using System.Threading;

// Per listener, only when enabled. A slot holds at most one charge, including
// while it waits for the first byte or drains the connection after the reply.
sealed class AddressLimit(int capacity, int limit)
{
    readonly Lock gate = new();
    readonly Dictionary<Prefix, int> active = new(capacity);
    readonly Prefix[] owners = new Prefix[capacity];

    // An IPv6 /64 can have the same numeric value as an IPv4 address.
    // Keep the families distinct, except for IPv4 on a dual-mode socket.
    readonly record struct Prefix(bool IPv4, ulong Bits)
    {
        internal static Prefix From(IPAddress address)
        {
            Span<byte> bytes = stackalloc byte[16];
            address.TryWriteBytes(bytes, out int size);
            if (size == 4 || address.IsIPv4MappedToIPv6)
                return new(true, BinaryPrimitives.ReadUInt32BigEndian(bytes[(size - 4)..]));
            return new(false, BinaryPrimitives.ReadUInt64BigEndian(bytes));
        }
    }

    internal bool TryTake(int slot, EndPoint? remote)
    {
        if (remote is not IPEndPoint endpoint) return false;
        var key = Prefix.From(endpoint.Address);
        // The test and the increment must be atomic across simultaneous
        // accepts. No socket operation or callback runs under this lock.
        lock (gate)
        {
            ref int count = ref CollectionsMarshal.GetValueRefOrAddDefault(active, key, out _);
            if (count >= limit) return false;
            count++;
            owners[slot] = key;
            return true;
        }
    }

    internal void Release(int slot)
    {
        lock (gate)
        {
            var key = owners[slot];
            ref int count = ref CollectionsMarshal.GetValueRefOrNullRef(active, key);
            if (--count == 0) active.Remove(key);
        }
    }
}
