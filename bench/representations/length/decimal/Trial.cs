using System.Diagnostics;
using System.Numerics;
using System.Runtime.CompilerServices;
using System.Text;

static partial class Trial
{
    const int Limit = 16 * 1024 * 1024;
    sealed class Rejection(int status) : Exception
    {
        internal int Status => status;
    }

    // Move the size branch after the arithmetic, then check only the
    // remaining syntax. The largest step is 10 * Limit + 9.
    static int Suffix<T>(ReadOnlySpan<T> s) where T : IBinaryInteger<T>
    {
        if (s.IsEmpty) throw new InvalidDataException();
        int n = 0;
        for (int i = 0; i < s.Length; i++)
        {
            int digit = int.CreateChecked(s[i]) - '0';
            if ((uint)digit > 9) throw new InvalidDataException();
            n = n * 10 + digit;
            if (n > Limit)
            {
                if (s[(i + 1)..].ContainsAnyExceptInRange(T.CreateChecked('0'), T.CreateChecked('9')))
                    throw new InvalidDataException();
                throw new Rejection(413);
            }
        }
        return n;
    }

    // At most eight digits fit in the allowance. Only longer spellings
    // need to skip leading zeroes. Every eight-digit value fits in Int32.
    static int Bounded<T>(ReadOnlySpan<T> s) where T : IBinaryInteger<T>
    {
        if (s.IsEmpty) throw new InvalidDataException();
        if (s.Length > 8)
        {
            int i = s.IndexOfAnyExcept(T.CreateChecked('0'));
            if (i < 0) return 0;
            s = s[i..];
            if (s.Length > 8)
            {
                if (s.ContainsAnyExceptInRange(T.CreateChecked('0'), T.CreateChecked('9')))
                    throw new InvalidDataException();
                throw new Rejection(413);
            }
        }
        int n = 0;
        foreach (T c in s)
        {
            int digit = int.CreateChecked(c) - '0';
            if ((uint)digit > 9) throw new InvalidDataException();
            n = n * 10 + digit;
        }
        if (n > Limit) throw new Rejection(413);
        return n;
    }

    static int Single<T>(ReadOnlySpan<T> s) where T : IBinaryInteger<T>
    {
        if (s.Length != 1) return Bounded(s);
        int digit = int.CreateChecked(s[0]) - '0';
        if ((uint)digit > 9) throw new InvalidDataException();
        return digit;
    }

    // Same significant-digit bound, moving uncommon work out of the loop.
    static int Compact<T>(ReadOnlySpan<T> s) where T : IBinaryInteger<T>
    {
        if (s.IsEmpty) return Invalid();
        if (s.Length > 8) s = Significant(s);
        int n = 0;
        foreach (T c in s)
        {
            int digit = int.CreateChecked(c) - '0';
            if ((uint)digit > 9) return Invalid();
            n = n * 10 + digit;
        }
        return n > Limit ? Oversized() : n;
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static ReadOnlySpan<T> Significant<T>(ReadOnlySpan<T> s) where T : IBinaryInteger<T>
    {
        int i = s.IndexOfAnyExcept(T.CreateChecked('0'));
        if (i < 0) return default;
        s = s[i..];
        if (s.Length <= 8) return s;
        if (s.ContainsAnyExceptInRange(T.CreateChecked('0'), T.CreateChecked('9')))
            throw new InvalidDataException();
        throw new Rejection(413);
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static int Invalid() => throw new InvalidDataException();

    [MethodImpl(MethodImplOptions.NoInlining)]
    static int Oversized() => throw new Rejection(413);

    // One unsigned comparison admits lengths 1..8. Keep direct throws
    // and no per-digit cap branch on this path.
    static int Guarded<T>(ReadOnlySpan<T> s) where T : IBinaryInteger<T>
    {
        if ((uint)(s.Length - 1) >= 8) return LongOrEmpty(s);
        int n = 0;
        foreach (T c in s)
        {
            int digit = int.CreateChecked(c) - '0';
            if ((uint)digit > 9) throw new InvalidDataException();
            n = n * 10 + digit;
        }
        if (n > Limit) throw new Rejection(413);
        return n;
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static int LongOrEmpty<T>(ReadOnlySpan<T> s) where T : IBinaryInteger<T>
    {
        if (s.IsEmpty) throw new InvalidDataException();
        int i = s.IndexOfAnyExcept(T.CreateChecked('0'));
        if (i < 0) return 0;
        s = s[i..];
        // One bounded re-entry. The first byte is nonzero and s is nonempty.
        if (s.Length <= 8) return Guarded(s);
        if (s.ContainsAnyExceptInRange(T.CreateChecked('0'), T.CreateChecked('9')))
            throw new InvalidDataException();
        throw new Rejection(413);
    }

    sealed class Input(string text)
    {
        public readonly string Text = text;
        public readonly byte[] Bytes = Encoding.Latin1.GetBytes(text);
    }

    // Cases from tests/library/framing_edges.py and #281's public regressions.
    // Negative sentinels model the two exception outcomes of Count.
    static void Check()
    {
        (string, int)[] cases = [
            ("0", 0), ("3", 3), ("05", 5), ("0003", 3), ("123", 123), ("4096", 4096),
            ("65536", 65536), ("16777216", Limit), ("00016777216", Limit),
            (new string('0', 1024), 0), (new string('0', 1024) + "3", 3),
            ("16777217", -413), ("167772160", -413), ("18446744073709551616", -413),
            ("18446744073709551616x", -400), ("16777217x", -400), ("", -400), ("+5", -400),
            ("-3", -400), ("1 0", -400), ("1\t0", -400), ("0x5", -400), ("5,5", -400),
            ("5, 6", -400), ("3,", -400), ("\u00ff", -400), ("3\u00ff", -400)
        ];
        foreach (var (text, expected) in cases)
        foreach (var (name, run) in Readers)
        {
            long result;
            try { result = run([new Input(text)], 1); }
            catch (InvalidDataException) { result = -400; }
            catch (Rejection ex) when (ex.Status == 413) { result = -413; }
            if (result != expected) throw new InvalidDataException($"{name} gave {result}, expected {expected}");
        }
        Console.Error.WriteLine($"{cases.Length} decimal cases passed for {Readers.Length} modes");
    }

    static void Main(string[] args)
    {
        Check();
        if (args is ["check"]) return;
        using var process = Process.GetCurrentProcess();
        string[] values = ["0", "3", "123", "4096", "65536", "16777216", "0003", new string('0', 1024) + "3"];
        bool reverse = args is ["reverse"];
        var random = new Random(reverse ? 282 : 281);
        var common = values[..5].Select(s => new Input(s)).ToArray();
        var mix = Enumerable.Range(0, 16384).Select(i => common[i % common.Length]).ToArray();
        Console.WriteLine("case,round,order,mode,iterations,process_ns,elapsed_ns,allocated_bytes,checksum");
        string[] labels = [..values[..7], "padded", "mix"];
        if (reverse) Array.Reverse(labels);
        foreach (var label in labels)
        {
            Input[] inputs = label == "mix" ? mix : [new Input(label == "padded" ? values[7] : label)];
            int count = label == "padded" ? 8192 : 1 << 20;
            long expected = inputs.Sum(x => (long)int.Parse(x.Text)) * (count / inputs.Length);
            foreach (var (_, run) in Readers) run(inputs, 4096);
            // One full rotation gives each mode each position once.
            for (int round = 0; round < Readers.Length; round++)
            {
                if (label == "mix") random.Shuffle(mix);
                for (int order = 0; order < Readers.Length; order++)
                {
                    int index = (round + order) % Readers.Length;
                    var (mode, run) = Readers[reverse ? Readers.Length - 1 - index : index];
                    var cpu = process.TotalProcessorTime;
                    long start = Stopwatch.GetTimestamp();
                    long before = GC.GetAllocatedBytesForCurrentThread();
                    long sum = run(inputs, count);
                    long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
                    var elapsed = Stopwatch.GetElapsedTime(start);
                    var used = process.TotalProcessorTime - cpu;
                    if (sum != expected) throw new InvalidDataException(mode);
                    Console.WriteLine(FormattableString.Invariant(
                        $"{label},{round},{order},{mode},{count},{used.TotalNanoseconds/count:F3},{elapsed.TotalNanoseconds/count:F3},{(double)bytes/count:F3},{sum}"));
                }
            }
        }
    }
}
