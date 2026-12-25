using System;
using System.Threading;

namespace Http11;

/// <summary>Limits the decoded request bytes reserved by every listener and
/// hosted connection that is given this instance.</summary>
public sealed class RequestBodyBudget
{
    private long _available;

    public RequestBodyBudget(long capacity)
    {
        ArgumentOutOfRangeException.ThrowIfNegative(capacity);
        Capacity = _available = capacity;
    }

    public long Capacity { get; }

    /// <summary>Bytes free at one instant. Another request may take them next.</summary>
    public long Available => Volatile.Read(ref _available);

    internal bool TryReserve(int bytes)
    {
        long free = Volatile.Read(ref _available);
        while (free >= bytes)
        {
            long observed = Interlocked.CompareExchange(ref _available, free - bytes, free);
            if (observed == free) return true;
            free = observed;
        }
        return false;
    }

    internal void Return(int bytes) => Interlocked.Add(ref _available, bytes);
}
