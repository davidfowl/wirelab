using System.Reflection;
using System.Runtime.InteropServices;

internal static class Boundary
{
    internal static void Check(Type buffer, string mode)
    {
        if (mode is not ("stock" or "plus")) throw new ArgumentException(nameof(mode));
        const int block = 8192;
        var data = new byte[16387];
        new Random(177).NextBytes(data);

        foreach (int declared in new[] { 8192, 8193, 16384, 16385, 16386, 16387 })
        foreach (bool split in new[] { false, true })
        {
            int crossing = Math.Min(block + 1, declared);
            Run(declared, split, crossing);
            if (declared > crossing) Run(declared, split, declared);
        }

        // A caller could pass the rental cap instead of the full length.
        // At 64 KiB staged the cap qualifies, but the real size is one
        // byte too large. Inspect before reading the complete retained body.
        const int large = 131073;
        var upload = new byte[large];
        new Random(178).NextBytes(upload);
        using (var body = (IDisposable)Activator.CreateInstance(buffer)!)
        {
            var append = buffer.GetMethod("Append")!.CreateDelegate<Action<ReadOnlySpan<byte>, int>>(body);
            append(upload.AsSpan(0, 65537), large);
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
            var tail = (byte[])buffer.GetField("tail", flags)!.GetValue(body)!;
            var pooled = (bool)buffer.GetField("pooled", flags)!.GetValue(body)!;
            if ((pooled, tail.Length) != (mode == "stock" ? (true, 65536) : (false, large)))
                throw new InvalidOperationException("Unexpected ownership at 65537 of 131073 bytes");
            append(upload.AsSpan(65537), large);
            var retain = buffer.GetMethod("Retain")!.CreateDelegate<Func<ReadOnlyMemory<byte>>>(body);
            if (!retain().Span.SequenceEqual(upload)) throw new InvalidOperationException("Large body changed");
        }

        void Run(int declared, bool split, int length)
        {
            using var body = (IDisposable)Activator.CreateInstance(buffer)!;
            var append = buffer.GetMethod("Append")!.CreateDelegate<Action<ReadOnlySpan<byte>, int>>(body);
            var retain = buffer.GetMethod("Retain")!.CreateDelegate<Func<ReadOnlyMemory<byte>>>(body);
            T Field<T>(string name) =>
                (T)buffer.GetField(name, BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(body)!;

            void Require(bool ok, string what)
            {
                if (!ok) throw new InvalidOperationException(
                    $"{mode} declared={declared} split={split} length={length}: {what}");
            }

            // Written itself can materialize the blocks. Inspect them without changing ownership.
            byte[] Inspect(int count, bool pooled, int capacity)
            {
                var tail = Field<byte[]>("tail");
                var full = Field<List<byte[]>?>("full");
                int used = Field<int>("used");
                var actual = (Field<int>("count"), Field<bool>("pooled"), tail.Length);
                Require(actual == (count, pooled, capacity),
                    $"expected (count, pooled, capacity) = {(count, pooled, capacity)}, got {actual}");
                int prefix = pooled && count > block ? block : 0;
                Require(prefix == 0 ? full is null :
                    full is [var first] && first.AsSpan().SequenceEqual(data.AsSpan(0, block)), "full blocks");
                Require(used == count - prefix &&
                    tail.AsSpan(0, used).SequenceEqual(data.AsSpan(prefix, used)), "tail contents");
                return tail;
            }

            if (split)
            {
                append(data.AsSpan(0, block - 1), declared);
                append(data.AsSpan(block - 1, 1), declared);
                Inspect(block, declared > block, block);
                append(data.AsSpan(block, length - block), declared);
            }
            else append(data.AsSpan(0, length), declared);

            // At 8193 the altered argument equals the declaration, denying the allocation.
            // Any body still staged beyond 16384 materializes at the next growth here.
            bool staged = length == block + 1 &&
                (mode == "stock" ? declared > 16384 : declared == 8193 || declared > 16386);
            var before = Inspect(length, staged, staged ? block : declared);
            var result = retain();
            var after = Inspect(length, false, staged ? length : declared);
            Require(ReferenceEquals(before, after) == !staged, "Retain allocation");
            Require(result.Span.SequenceEqual(data.AsSpan(0, length)) &&
                MemoryMarshal.TryGetArray(result, out var segment) && segment.Offset == 0 &&
                ReferenceEquals(segment.Array, after), "retained memory");
        }
    }
}
