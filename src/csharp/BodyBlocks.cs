using System;
using System.Collections.Generic;
using System.Numerics;
using System.Threading;

// Cleared upload blocks for the next upload. The shared pool lost most of the
// blocks of a burst and allocated them again (#4). A timer lets go of the
// blocks that nobody needed since its last visit. See spec/vigil/body_blocks.vigil.
internal sealed class BodyBlocks
{
    const int Smallest = 8 * 1024, Sizes = 5;
    // One shelf per CPU. A single lock made four uploading threads wait.
    internal static BodyBlocks Shared { get; } =
        new(Environment.ProcessorCount, Math.Max(32, 128 / Environment.ProcessorCount), TimeSpan.FromSeconds(10));

    sealed class Shelf
    {
        public readonly Lock Gate = new();
        public readonly Stack<byte[]>[] Stocks = new Stack<byte[]>[Sizes];
        // The fewest blocks of each size on hand since the last visit.
        public readonly int[] Spare = new int[Sizes];
        // Bytes lent and given back. bench/csharp/PoolProbe.cs reads them.
        public long Rented, Returned;

        public Shelf()
        {
            for (int i = 0; i < Sizes; i++) Stocks[i] = new();
        }
    }

    readonly Shelf[] shelves;
    readonly int most;
    readonly TimeSpan rest;
    readonly Lock gate = new();
    readonly Timer timer;
    volatile bool visiting;

    internal BodyBlocks(int cpus, int most, TimeSpan rest)
    {
        shelves = new Shelf[cpus];
        for (int i = 0; i < cpus; i++) shelves[i] = new();
        this.most = most;
        this.rest = rest;
        // Do not keep the context of the first upload alive.
        bool flows = !ExecutionContext.IsFlowSuppressed();
        if (flows) ExecutionContext.SuppressFlow();
        try { timer = new(static state => ((BodyBlocks)state!).Visit(), this, Timeout.InfiniteTimeSpan, Timeout.InfiniteTimeSpan); }
        finally { if (flows) ExecutionContext.RestoreFlow(); }
    }

    static int Index(int size) => BitOperations.Log2((uint)size / Smallest);

    // This CPU's shelf comes first. A count may be stale until we hold the lock.
    public byte[] Rent(int size)
    {
        size = (int)BitOperations.RoundUpToPowerOf2((uint)Math.Max(size, Smallest));
        int index = Index(size), own = Thread.GetCurrentProcessorId() % shelves.Length;
        for (int i = 0; i < shelves.Length; i++)
        {
            var shelf = shelves[(own + i) % shelves.Length];
            var stock = shelf.Stocks[index];
            if (i > 0 && stock.Count == 0) continue;
            lock (shelf.Gate)
            {
                if (i == 0) shelf.Rented += size;
                if (!stock.TryPop(out var block)) continue;
                shelf.Spare[index] = Math.Min(shelf.Spare[index], stock.Count);
                return block;
            }
        }
        // Uninitialized memory could still hold what the collector freed.
        return new byte[size];
    }

    // Clear the block while it still has one owner.
    public void Return(byte[] block)
    {
        block.AsSpan().Clear();
        int index = Index(block.Length), own = Thread.GetCurrentProcessorId() % shelves.Length;
        for (int i = 0; i < shelves.Length; i++)
        {
            var shelf = shelves[(own + i) % shelves.Length];
            var stock = shelf.Stocks[index];
            if (i > 0 && stock.Count == most) continue;
            lock (shelf.Gate)
            {
                if (i == 0) shelf.Returned += block.Length;
                if (stock.Count == most) continue;
                stock.Push(block);
            }
            if (!visiting) Begin();
            return;
        }
    }

    void Begin()
    {
        lock (gate)
        {
            if (visiting) return;
            visiting = true;
            timer.Change(rest, rest);
        }
    }

    void Visit()
    {
        lock (gate)
        {
            // Say so first. A block that comes back behind this look then
            // starts the visits again.
            visiting = false;
            bool empty = true;
            foreach (var shelf in shelves)
            {
                lock (shelf.Gate)
                {
                    for (int i = 0; i < Sizes; i++)
                    {
                        var stock = shelf.Stocks[i];
                        for (int n = shelf.Spare[i]; n > 0; n--) stock.Pop();
                        shelf.Spare[i] = stock.Count;
                        empty &= stock.Count == 0;
                    }
                }
            }
            if (empty) timer.Change(Timeout.InfiniteTimeSpan, Timeout.InfiniteTimeSpan);
            else visiting = true;
        }
    }
}
