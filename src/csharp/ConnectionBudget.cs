using System;
using System.Threading;

namespace Http11;

/// <summary>Limits the total connection slots of cooperating listeners and
/// individually hosted HTTP connections. The host owns any listen queues.</summary>
public sealed class ConnectionBudget
{
    private int available;

    public ConnectionBudget(int capacity)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(capacity);
        Capacity = available = capacity;
    }

    public int Capacity { get; }

    /// <summary>Free slots at one instant. Only starting an owner reserves them.</summary>
    public int Available => Volatile.Read(ref available);

    // #448, spec/CONNECTIONS.md. Reserve a pool in one step before the first
    // accept. This gives each listener its share with no contention between
    // listeners on the per-accept path. A hosted stream needs just one slot.
    internal Reservation Reserve(int slots)
    {
        int free = Available;
        while (free >= slots)
        {
            int observed = Interlocked.CompareExchange(ref available, free - slots, free);
            if (observed == free) return new Reservation(this, slots);
            free = observed;
        }
        throw new ConnectionBudgetExceededException();
    }

    // Each reservation belongs to one using scope. Never return it from
    // a cancellation callback: a draining owner may still have live peers.
    internal readonly struct Reservation(ConnectionBudget owner, int slots) : IDisposable
    {
        public void Dispose() => Interlocked.Add(ref owner.available, slots);
    }
}

/// <summary>The shared connection budget could not admit the whole owner.
/// No listener was started and no HTTP bytes were read or written.</summary>
public sealed class ConnectionBudgetExceededException : InvalidOperationException
{
    internal ConnectionBudgetExceededException() : base("Insufficient slots in the shared connection budget.") { }
}
