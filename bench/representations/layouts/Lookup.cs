#:property PublishAot=false
// dotnet run --file Lookup.cs -c Release
// Isolate access after validation. The validator already emitted the ordered
// descriptors with field IDs. IDs here stand for a small set of known names.
// All lookups ask for the first occurrence of the same last field.
using System.Diagnostics;
using System.Runtime.CompilerServices;

var process = Process.GetCurrentProcess();
Console.WriteLine("fields,reads,round,strategy,iterations,cpu_ns,bytes_per_op");
foreach (int count in new[] { 4, 32, 100 })
{
    var fields = new Field[count];
    var data = new byte[32 * count];
    for (int i = 0; i < count; ++i)
    {
        fields[i] = new Field(i == count - 1 ? 1 : 0, i * 32 + 12, 16);
        data[fields[i].Start] = (byte)(i + 1);
    }
    foreach (int reads in new[] { 0, 1, 8 })
    {
        const int iterations = 2_000_000;
        var modes = Enum.GetValues<Mode>();
        foreach (var mode in modes) Run(mode, fields, data, reads, 10_000);
        for (int round = 0; round < 6; ++round)
        for (int j = 0; j < modes.Length; ++j)
        {
            var mode = modes[(j + round) % modes.Length];
            var start = process.TotalProcessorTime;
            long allocated = GC.GetAllocatedBytesForCurrentThread();
            int result = Run(mode, fields, data, reads, iterations);
            allocated = GC.GetAllocatedBytesForCurrentThread() - allocated;
            var elapsed = process.TotalProcessorTime - start;
            if (result != iterations * reads * count) throw new Exception("Mismatched lookup");
            Console.WriteLine(FormattableString.Invariant(
                $"{count},{reads},{round},{mode},{iterations},{elapsed.TotalNanoseconds / iterations:F2},{allocated / iterations}"));
        }
    }
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int Run(Mode mode, Field[] fields, byte[] data, int reads, int iterations)
{
    int sum = 0;
    for (int i = 0; i < iterations; i++) sum += Handle(mode, fields, data, reads);
    return sum;
}

[MethodImpl(MethodImplOptions.NoInlining)]
static int Handle(Mode mode, Field[] fields, byte[] data, int reads)
{
    // Project stands for selecting one slot while consuming validator events.
    // The extra traversal here charges for each test, even if no lookups follow.
    Field match = default;
    if (mode == Mode.Project)
        foreach (var f in fields)
            if (f.Id == 1 && match.Length == 0) match = f;
    int sum = 0;
    for (int i = 0; i < reads; ++i)
    {
        if (mode == Mode.Scan || match.Length == 0) match = Find(fields, 1);
        sum += data.AsSpan(match.Start, match.Length)[0];
    }
    return sum;
}

[MethodImpl(MethodImplOptions.NoInlining)]
static Field Find(Field[] fields, int id)
{
    foreach (var f in fields) if (f.Id == id) return f;
    throw new InvalidOperationException();
}

readonly record struct Field(int Id, int Start, int Length);
enum Mode { Scan, CacheFirstRead, Project }
