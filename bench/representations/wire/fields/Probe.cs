using System;
using System.Diagnostics;
using System.Text;
using Http11;

sealed partial class Wire
{
    static void Main(string[] args)
    {
        var none = HeaderProjection.None;
        var one = HeaderProjection.Select("x-trace");
        var many = HeaderProjection.Select("x-flags", "x-group", "x-extra", "x-trace");
        var length = HeaderProjection.Select("content-length");
        var cases = new (string Label, string Name, string? Key, HeaderProjection? Plan, bool Selected)[]
        {
            ("host", "Host", "host", none, false),
            ("lower", "host", "host", none, false),
            ("mixed", "HoST", "host", one, false),
            ("length", "Content-Length", "content-length", none, false),
            ("lower-length", "content-length", "content-length", none, false),
            ("capture-length", "Content-Length", "content-length", length, true),
            ("ignore", "X-Trace", null, none, false),
            ("miss", "X-Other", null, many, false),
            ("select", "X-Trace", null, one, true),
            ("last", "X-Trace", null, many, true),
            ("ordinary", "X-Trace", null, null, true),
            ("type", "Content-Type", null, null, true)
        };
        int count = int.Parse(args[0]);
        using var process = Process.GetCurrentProcess();
        foreach (var (label, name, key, plan, selected) in cases)
        {
            var raw = Encoding.ASCII.GetBytes(name);
            string text = key == "content-length" ? "4096" : "site";
            var line = Encoding.ASCII.GetBytes(name + ": " + text + "\t");
            string expected = selected ? name.ToLowerInvariant() : key ?? "";
            string value = selected || key == "host" ? text : "";
            var actual = Field(plan, out bool keep, line);
            if (actual != (expected, value) || keep != selected || ProtocolName(raw) != key ||
                plan?.Match(raw) != (plan != null && selected ? expected : null))
                throw new InvalidOperationException(label);
            if (label is "host" or "lower" or "mixed" or "length" or "lower-length" or "ignore")
                Measure("protocol", n => ProtocolLoop(raw, n), key?.Length ?? 0);
            if (plan != null && label is "host" or "capture-length" or "select" or "miss" or "last")
                Measure("match", n => MatchLoop(plan, raw, n), selected ? expected.Length : 0);
            Measure("field", n => FieldLoop(plan, line, n), expected.Length + value.Length + (selected ? 1 : 0));

            void Measure(string operation, Func<int, int> run, int unit)
            {
                if (run(8192) != unit * 8192) throw new InvalidOperationException();
                var cpu = process.TotalProcessorTime;
                long allocated = GC.GetAllocatedBytesForCurrentThread();
                long start = Stopwatch.GetTimestamp();
                int result = run(count);
                long ns = (long)Stopwatch.GetElapsedTime(start).TotalNanoseconds;
                allocated = GC.GetAllocatedBytesForCurrentThread() - allocated;
                long cpuNs = (long)(process.TotalProcessorTime - cpu).TotalNanoseconds;
                if (result != unit * count) throw new InvalidOperationException(label);
                Console.WriteLine($"{label},{operation},{count},{cpuNs},{ns},{allocated},{result}");
            }
        }
    }

    static int ProtocolLoop(byte[] name, int n)
    {
        int sum = 0;
        for (int i = 0; i < n; i++) sum += ProtocolName(name)?.Length ?? 0;
        return sum;
    }

    static int MatchLoop(HeaderProjection plan, byte[] name, int n)
    {
        int sum = 0;
        for (int i = 0; i < n; i++) sum += plan.Match(name)?.Length ?? 0;
        return sum;
    }

    static int FieldLoop(HeaderProjection? plan, byte[] line, int n)
    {
        int sum = 0;
        for (int i = 0; i < n; i++)
        {
            var (name, value) = Field(plan, out bool selected, line);
            sum += name.Length + value.Length + (selected ? 1 : 0);
        }
        return sum;
    }
}
