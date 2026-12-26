#:property PublishAot=false
// Run with DOTNET_TieredCompilation=0 dotnet run -c Release --file Retention.cs
// Input is one fully validated field block with known value offsets. No parsing,
// sockets, transport ownership or pooling. Every retained slice has its own
// immutable backing owner per message. Never expose a reused transport buffer.
using System.Diagnostics;
using System.Globalization;
using System.Runtime.CompilerServices;
using System.Text;

CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
using var process = Process.GetCurrentProcess();
Console.WriteLine("head_bytes,values,mode,round,allocated_B,live_B,cpu_ns");
foreach (int size in new[] { 1024, 8192 })
{
    var lines = string.Concat(Enumerable.Range(0, 32).Select(i => $"X-{i:D2}: {i:D16}\r\n"));
    var input = Encoding.ASCII.GetBytes(lines + "Pad: " + new string('p', size - lines.Length - 9) + "\r\n\r\n");
    if (input.Length != size) throw new Exception();
    foreach (int count in new[] { 1, 32 })
    {
        var modes = Enum.GetValues<Mode>();
        foreach (var mode in modes) Measure(input, count, mode, 0, process);
        for (int round = 1; round <= 6; round++)
        {
            Array.Reverse(modes);
            foreach (var mode in modes) Measure(input, count, mode, round, process);
        }
    }
}

// Caller supplies the same number of ReadOnlyMemory slots in every case.
// Exclude these common handles from both live and allocated bytes.
// Slice, Detach and Pack start by taking ownership of the entire head.
// Project copies directly from borrowed input while it remains valid.
// Fixed-width values favor packing. Real applications also need offsets.
[MethodImpl(MethodImplOptions.NoInlining)]
static void Save(byte[] input, Span<ReadOnlyMemory<byte>> result, Mode mode)
{
    byte[] source = mode == Mode.Project ? input : input.AsSpan().ToArray();
    byte[]? packed = mode is Mode.Pack or Mode.Project ? new byte[result.Length * 16] : null;
    for (int i = 0; i < result.Length; i++)
    {
        var value = source.AsMemory(24 * i + 6, 16);
        if (packed != null)
        {
            var slot = packed.AsMemory(16 * i, 16);
            value.CopyTo(slot);
            result[i] = slot;
        }
        else result[i] = mode == Mode.Slice ? value : value.ToArray();
    }
}

static void Measure(byte[] input, int count, Mode mode, int round, Process process)
{
    // Separate post-collection live storage (2,048 messages) from CPU with
    // a shorter lifetime (32 messages). Forced collections stay outside timing.
    const int held = 2048;
    var roots = new ReadOnlyMemory<byte>[held * count];
    long before = GC.GetTotalMemory(true);
    for (int i = 0; i < held; i++) Save(input, roots.AsSpan(i * count, count), mode);
    long live = GC.GetTotalMemory(true) - before;
    for (int i = 0; i < roots.Length; i++)
        if (!roots[i].Span.SequenceEqual(input.AsSpan((i % count) * 24 + 6, 16))) throw new Exception();
    Array.Clear(roots);
    GC.Collect();
    int iterations = round == 0 ? 4096 : 131072;
    var start = process.TotalProcessorTime;
    long allocated = GC.GetAllocatedBytesForCurrentThread();
    for (int i = 0; i < iterations; i++)
        Save(input, roots.AsSpan((i & 31) * count, count), mode);
    allocated = GC.GetAllocatedBytesForCurrentThread() - allocated;
    double cpu = (process.TotalProcessorTime - start).TotalNanoseconds;
    GC.KeepAlive(roots);
    if (round > 0)
        Console.WriteLine($"{input.Length},{count},{mode},{round},{(double)allocated / iterations:F1},{(double)live / held:F1},{cpu / iterations:F1}");
}

enum Mode { Slice, Detach, Pack, Project }
