using System.Runtime.InteropServices;
using System.Text;

sealed partial class Wire
{
    // Linux CLOCK_PROCESS_CPUTIME_ID includes GC and runtime threads.
    [StructLayout(LayoutKind.Sequential)]
    struct Timespec { public long Seconds, Nanoseconds; }

    [DllImport("libc")]
    static extern int clock_gettime(int clock, out Timespec value);

    static long Cpu()
    {
        if (clock_gettime(2, out var value) != 0) throw new InvalidOperationException();
        return 1_000_000_000 * value.Seconds + value.Nanoseconds;
    }

    delegate (string Method, string Target, int Error) Parse(ReadOnlySpan<byte> line);

    static void Run(Parse parse, byte[] line, int count)
    {
        int check = 0;
        for (int i = 0; i < count; i++)
        {
            var r = parse(line);
            check += r.Method.Length + r.Target.Length + r.Error;
        }
        if (check != count * (line.Length - 10)) throw new InvalidDataException();
    }

    static void Main()
    {
        // Set equivalence only. No malformed requests are generated.
        for (int i = 0; i <= 255; i++)
            if (TokenBytes.Contains((byte)i) != Token((char)i) ||
                TargetBytes.Contains((byte)i) != (i >= '!' && i <= '~' && i != '#'))
                throw new InvalidDataException();

        Parse[] variants = [Base, MethodOnly, TargetOnly, Both];
        (string Name, string Method, string Target, int Count)[] cases = [
            // bench/representations/specialize and bench/csharp/Exchange.cs
            ("root", "GET", "/", 524288),
            ("links", "GET", "/control/links", 524288),
            ("absolute", "GET", "http://example.org/control/links?q=yes", 262144),
            ("escaped", "GET", "/" + string.Concat(Enumerable.Repeat("item%20", 128)), 65536),
            ("long-target", "GET", "/" + new string('a', 4095), 16384),
            // tests/server/method_checks.py and tests/client/request_checks.py
            ("post", "POST", "/echo", 524288),
            ("extension", "M-SEARCH", "/hello", 524288),
            // tests/library/rfc9112.py repeated M shape shortened to fit the line budget.
            ("long-method", new string('M', 4096), "/", 16384)
        ];
        int[] sequence = [0, 1, 3, 2];
        Console.WriteLine("case,round,position,variant,count,cpu_ns,allocated_bytes");
        foreach (var (name, method, target, count) in cases)
        {
            byte[] line = Encoding.ASCII.GetBytes($"{method} {target} HTTP/1.1");
            foreach (var parse in variants)
            {
                if (parse(line) != (method, target, 0)) throw new InvalidDataException();
                Run(parse, line, count / 8);
            }
            // Four orders balance positions and immediate neighbors. Repeat in reverse.
            for (int round = 0; round < 8; round++)
            for (int pos = 0; pos < 4; pos++)
            {
                var parse = variants[(sequence[pos] + (round < 4 ? round : 7 - round)) % 4];
                long start = Cpu();
                long before = GC.GetAllocatedBytesForCurrentThread();
                Run(parse, line, count);
                long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
                long elapsed = Cpu() - start;
                Console.WriteLine($"{name},{round},{pos},{parse.Method.Name},{count},{elapsed},{bytes}");
            }
        }
    }
}
