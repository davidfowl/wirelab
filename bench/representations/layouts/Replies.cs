#:property PublishAot=false
// DOTNET_TieredCompilation=0 dotnet run --file Replies.cs -c Release
// Already validated, immutable metadata. The in-memory sink copies all bytes.
// Scatter models two spans only. No socket, TLS, kernel vector setup or partial writes.
using System.Diagnostics;
using System.Runtime.CompilerServices;
using System.Text;

const int count = 2_000_000;
using var process = Process.GetCurrentProcess();
byte[][] tails = [
    "Date: Tue, 01 Dec 2026 00:00:00 GMT\r\nContent-Length: 0\r\n\r\n"u8.ToArray(),
    "Date: Tue, 01 Dec 2026 00:00:01 GMT\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"u8.ToArray()
];
Console.WriteLine("fields,prefix_bytes,round,mode,process_ns,elapsed_ns,allocated_bytes,checksum");
foreach (int n in new[] { 0, 4, 32 })
{
    var lines = Enumerable.Range(0, n).Select(i => $"X-Item-{i}: value-{i}\r\n")
        .Prepend("HTTP/1.1 200 OK\r\n").ToArray();
    var fields = lines.Select(s => Encoding.ASCII.GetBytes(s)).ToArray();
    var prefix = Encoding.ASCII.GetBytes(string.Concat(lines));
    var output = new byte[prefix.Length + tails.Max(t => t.Length)];
    var scratch = new byte[output.Length];
    long expected = -1;
    for (int round = -1; round < 6; round++)
    for (int order = 0; order < 3; order++)
    {
        var mode = (Mode)((order + round + 3) % 3);
        foreach (var tail in tails)
        {
            output.AsSpan().Fill(255);
            scratch.AsSpan().Fill(255);
            int length = Write(mode, fields, prefix, tail, scratch, output);
            if (!output.AsSpan(0, length).SequenceEqual(prefix.Concat(tail).ToArray()))
                throw new InvalidOperationException();
        }
        int iterations = round < 0 ? 20_000 : count;
        long sum = 0;
        var cpu = process.TotalProcessorTime;
        long start = Stopwatch.GetTimestamp();
        long before = GC.GetAllocatedBytesForCurrentThread();
        for (int i = 0; i < iterations; i++)
        {
            int length = Write(mode, fields, prefix, tails[(i >> 6) & 1], scratch, output);
            sum += output[i % length];
        }
        long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
        var elapsed = Stopwatch.GetElapsedTime(start);
        var used = process.TotalProcessorTime - cpu;
        if (round < 0) continue;
        if (expected < 0) expected = sum;
        if (expected != sum) throw new InvalidOperationException();
        Console.WriteLine(FormattableString.Invariant(
            $"{n},{prefix.Length},{round},{mode},{used.TotalNanoseconds/count:F2},{elapsed.TotalNanoseconds/count:F2},{(double)bytes/count:F3},{sum}"));
    }
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int Write(Mode mode, byte[][] fields, byte[] prefix, byte[] tail, Span<byte> scratch, Span<byte> output)
{
    if (mode == Mode.Scatter) return Sink(prefix, tail, output);
    int length = 0;
    if (mode == Mode.Lines)
    {
        foreach (var field in fields)
        {
            field.CopyTo(scratch[length..]);
            length += field.Length;
        }
    }
    else
    {
        prefix.CopyTo(scratch);
        length = prefix.Length;
    }
    tail.CopyTo(scratch[length..]);
    return Sink(scratch[..(length + tail.Length)], default, output);
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int Sink(ReadOnlySpan<byte> first, ReadOnlySpan<byte> second, Span<byte> output)
{
    first.CopyTo(output);
    second.CopyTo(output[first.Length..]);
    return first.Length + second.Length;
}

enum Mode { Lines, Prepared, Scatter }
