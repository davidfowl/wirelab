using System;
using System.Buffers;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

// Observe the actual compiled search set. Exercise the reader with controlled
// refills so TCP coalescing cannot hide a missed split or suffix.
static class BufferedLine
{
    const BindingFlags PrivateStatic = BindingFlags.NonPublic | BindingFlags.Static;
    delegate int Probe(ReadOnlySpan<byte> input, int cap, out int stop);

    static bool Matches(Probe probe, ReadOnlySpan<byte> input, int cap, int length, int firstStop) =>
        probe(input, cap, out int stop) == length && stop == firstStop;

    sealed class Cut(byte[] data, int first) : MemoryStream(data)
    {
        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            if (Position == 0) buffer = buffer[..Math.Min(first, buffer.Length)];
            return base.ReadAsync(buffer, token);
        }
    }

    static void Check(Type wire, byte[] line, int cut, int cap, bool accepted)
    {
        using var stream = new Cut([..line, 13, 10, 90, 13, 10], cut);
        const BindingFlags instance = BindingFlags.Instance | BindingFlags.NonPublic;
        var constructor = wire.GetConstructor(instance, null, [typeof(Stream), typeof(CancellationToken)], null)!;
        using var reader = (IDisposable)constructor.Invoke([stream, CancellationToken.None]);
        var read = wire.GetMethod("ReadLineBytes", instance)!
            .CreateDelegate<Func<int, ValueTask<ReadOnlyMemory<byte>>>>(reader);
        ReadOnlyMemory<byte> value;
        try { value = read(cap).GetAwaiter().GetResult(); }
        catch (InvalidDataException) when (!accepted) { return; }
        // A subsequent read may reuse the buffer that holds this line.
        if (!accepted || !value.Span.SequenceEqual(line) ||
            !read(1).GetAwaiter().GetResult().Span.SequenceEqual("Z"u8))
            throw new InvalidDataException($"Wrong boundary at cut {cut} with cap {cap}");
    }

    public static void Inspect(string path)
    {
        var assembly = Assembly.LoadFile(Path.GetFullPath(path));
        var wire = assembly.GetType("Wire", true)!;
        var table = assembly.GetType("LineTable", true)!;
        var field = table.GetField("Cells", PrivateStatic)!;
        var method = table.GetMethod("Step")!;
        if (!BitConverter.IsLittleEndian || !field.IsInitOnly || field.Module != method.Module ||
            method.GetMethodBody()!.ExceptionHandlingClauses.Count != 0 || !method.IsStatic ||
            method.ReturnType != typeof(int) || method.IsGenericMethod ||
            !method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(int), typeof(int) }))
            throw new InvalidDataException("Unexpected line table metadata");
        var stops = (SearchValues<byte>)wire.GetField("LineStops", PrivateStatic)!.GetValue(null)!;
        var probe = wire.GetMethod("BufferedLength", PrivateStatic)!.CreateDelegate<Probe>();
        // Hit a range of offsets across SIMD widths, including the first
        // and last byte. Reject a forbidden byte even before a valid CRLF.
        int cases = 0;
        foreach (int width in new[] { 0, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 8189 })
        {
            var data = new byte[width + 5];
            data.AsSpan(0, width).Fill(65);
            if (!Matches(probe, data.AsSpan(0, width), width, -1, -1))
                throw new InvalidDataException($"No stop in {width} bytes");
            cases++;
            for (int i = 0; i < 256; i++)
            {
                bool allowed = i == 9 || i is >= 32 and <= 126 or >= 128;
                data[width] = (byte)i;
                "\r\n\0\n"u8.CopyTo(data.AsSpan(width + 1));
                // Over-cap and incomplete lines still report the first stop.
                int firstStop = allowed ? width + 1 : width;
                if (!Matches(probe, data, width + 1, allowed ? width + 1 : -1, firstStop) ||
                    !Matches(probe, data, width, -1, firstStop) ||
                    !Matches(probe, data.AsSpan(0, width + 2), width + 1, -1, firstStop))
                    throw new InvalidDataException($"First stop at {width}, byte {i}");
                data[width] = 13;
                data[width + 1] = (byte)i;
                if (!Matches(probe, data, width, i == 10 ? width : -1, width))
                    throw new InvalidDataException($"After CR at {width}, byte {i}");
                cases += 4;
            }
        }

        int reads = 0;
        for (int i = 0; i < 256; i++)
            for (int cut = 1; cut <= 8; cut++)
            {
                Check(wire, [65, (byte)i, 66], cut, 3, i == 9 || i is >= 32 and <= 126 or >= 128);
                reads++;
            }
        foreach (int width in new[] { 0, 1, 8190, 8191, 8192, 8193 })
        {
            byte[] line = new byte[width];
            Array.Fill(line, (byte)65);
            foreach (int cut in new[] { 1, Math.Max(1, width), width + 1, width + 2 })
                foreach (int cap in new[] { 0, 8192 })
                {
                    Check(wire, line, cut, cap, width <= cap);
                    reads++;
                }
        }
        Console.WriteLine(JsonSerializer.Serialize(new {
            code = Convert.ToHexString(method.GetMethodBody()!.GetILAsByteArray()!),
            token = Convert.ToHexString(BitConverter.GetBytes(field.MetadataToken)),
            cells = (int[])field.GetValue(null)!,
            stops = Enumerable.Range(0, 256).Select(i => stops.Contains((byte)i)), cases, reads
        }));
    }
}
