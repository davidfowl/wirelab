using System.Diagnostics;
using System.Globalization;
using System.Reflection;
using System.Runtime.InteropServices;

CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
var library = Assembly.LoadFrom(Path.GetFullPath(args[0]));
var type = library.GetType("Wire", throwOnError: true)!;
const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
var ctor = type.GetConstructor(flags, null, [typeof(Stream), typeof(CancellationToken)], null)!;
var method = type.GetMethod("ReadLineBytes", flags)!;
int cap = (int)library.GetType("Http11.Limits")!.GetField("LineBytes",
    BindingFlags.NonPublic | BindingFlags.Static)!.GetRawConstantValue()!;
var cases = new (string Name, int Length, int Step, int Iterations)[] {
    ("tiny", 4, 0, 524288),
    ("tiny-split", 4, 2, 524288),
    ("long", 4096, 0, 131072),
    ("long-halves", 4096, 2048, 32768),
    ("long-64", 4096, 64, 16384),
    ("long-cr-lf", 4096, 4097, 32768),
    ("long-byte", 4096, 1, 1024)
};
foreach (var (name, length, step, count) in cases)
{
    var stream = new Segments(length, step);
    using var wire = (IDisposable)ctor.Invoke([stream, CancellationToken.None]);
    var read = method.CreateDelegate<Func<int, ValueTask<ReadOnlyMemory<byte>>>>(wire);
    int Rented(string field) => ((byte[]?)type.GetField(field, flags)!.GetValue(wire))?.Length ?? 0;

    Batch(read, cap, stream, count / 8);
    int input = Rented("input"), split = Rented("splitLine");
    _ = Clock.CpuNs();
    _ = Stopwatch.GetTimestamp();
    long allocated = GC.GetAllocatedBytesForCurrentThread();
    long cpu = Clock.CpuNs();
    long start = Stopwatch.GetTimestamp();
    Batch(read, cap, stream, count);
    var elapsed = Stopwatch.GetElapsedTime(start);
    cpu = Clock.CpuNs() - cpu;
    allocated = GC.GetAllocatedBytesForCurrentThread() - allocated;
    if (input != Rented("input") || split != Rented("splitLine"))
        throw new Exception("Read capacity changed after warmup");
    Console.WriteLine($"{name},{count},{length},{stream.ReadsPerPair},{input},{split},{allocated},{cpu},{elapsed.TotalNanoseconds:F0}");
}

static void Batch(Func<int, ValueTask<ReadOnlyMemory<byte>>> read, int cap, Segments stream, int count)
{
    long initial = stream.Reads;
    for (int i = 0; i < count; i++)
    {
        // Check the first borrowed memory before reading the suffix.
        if (!read(cap).GetAwaiter().GetResult().Span.SequenceEqual(stream.Line) ||
            !read(cap).GetAwaiter().GetResult().Span.SequenceEqual(Segments.Suffix))
            throw new Exception("Unexpected line or suffix");
    }
    if (stream.Reads - initial != (long)count * stream.ReadsPerPair)
        throw new Exception("Unexpected refill count");
}

// Synchronous completions isolate the reader and copying from scheduling.
// Every final read includes the next line after LF, even for byte-at-a-time input.
sealed class Segments : Stream
{
    public static ReadOnlySpan<byte> Suffix => "Y: next"u8;
    public ReadOnlySpan<byte> Line => bytes.AsSpan(0, length);
    public int ReadsPerPair => ends.Length;
    public long Reads { get; private set; }
    readonly int length;
    readonly byte[] bytes;
    readonly int[] ends;
    int index;

    public Segments(int length, int step)
    {
        this.length = length;
        bytes = new byte[length + 2 + Suffix.Length + 2];
        "X: "u8.CopyTo(bytes);
        for (int i = 3; i < length; i++) bytes[i] = (byte)('a' + i % 23);
        "\r\n"u8.CopyTo(bytes.AsSpan(length));
        Suffix.CopyTo(bytes.AsSpan(length + 2));
        "\r\n"u8.CopyTo(bytes.AsSpan(bytes.Length - 2));
        var cuts = new List<int>();
        if (step == length + 1) cuts.Add(step);
        else if (step == 1)
            for (int i = 1; i < length + 2; i++) cuts.Add(i);
        else if (step > 0)
            for (int i = step; i < length; i += step) cuts.Add(i);
        cuts.Add(bytes.Length);
        ends = cuts.ToArray();
    }

    public override ValueTask<int> ReadAsync(Memory<byte> destination, CancellationToken token = default)
    {
        int start = index == 0 ? 0 : ends[index - 1];
        int size = ends[index++] - start;
        bytes.AsSpan(start, size).CopyTo(destination.Span);
        if (index == ends.Length) index = 0;
        Reads++;
        return new(size);
    }

    public override bool CanRead => true;
    public override bool CanSeek => false;
    public override bool CanWrite => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override int Read(byte[] b, int offset, int count) => throw new NotSupportedException();
    public override void Write(byte[] b, int offset, int count) => throw new NotSupportedException();
    public override void Flush() => throw new NotSupportedException();
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
}

static class Clock
{
    [StructLayout(LayoutKind.Sequential)]
    struct Timespec { public long Seconds, Nanoseconds; }

    [DllImport("libc")]
    static extern int clock_gettime(int clock, out Timespec time);

    public static long CpuNs()
    {
        // Linux CLOCK_THREAD_CPUTIME_ID excludes preemption and other threads.
        if (clock_gettime(3, out var time) != 0) throw new Exception("Thread CPU clock unavailable");
        return time.Seconds * 1_000_000_000L + time.Nanoseconds;
    }
}
