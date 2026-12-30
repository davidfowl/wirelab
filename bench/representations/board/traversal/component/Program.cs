using Http11;

static partial class Scans
{
    delegate bool Scan(IReadOnlyList<HttpField> fields, out HttpField? condition);
    static readonly Scan[] Methods = [Stock, Indexed, TryCondition, Indexed];

    static void Cases()
    {
        HttpField tag = new("if-match", "\"1\"");
        HttpField any = new("if-none-match", "*");
        HttpField other = new("host", "example.org");
        Expect([other], true, null);
        Expect([tag, other], true, tag);
        Expect([other, any], true, any);
        Expect([tag, other, any], false, null);
        Expect([new("if-match", "*")], false, null);
        Expect([new("if-none-match", "W/\"1\"")], false, null);

        static void Expect(HttpField[] fields, bool ok, HttpField? expected)
        {
            foreach (var scan in Methods)
                foreach (var list in new IReadOnlyList<HttpField>[] { fields, Array.AsReadOnly(fields) })
                    if (scan(list, out var found) != ok || (ok && found != expected))
                        throw new InvalidDataException("condition check");
        }
    }

    static void Main()
    {
        Cases();
        Console.WriteLine("ready");
        while (Console.ReadLine() is string row)
        {
            var args = row.Split(' ');
            var scan = Methods[int.Parse(args[0])];
            var fields = new HttpField[int.Parse(args[1])];
            Array.Fill(fields, new HttpField("x-extra", "value"));
            HttpField? expected = null;
            if (args[2] != "missing")
                expected = fields[args[2] == "first" ? 0 : fields.Length - 1] = new("if-none-match", "\"1\"");
            IReadOnlyList<HttpField> list = args[3] == "array" ? fields : Array.AsReadOnly(fields);
            int count = int.Parse(args[4]);
            Run(scan, list, expected, 1024);
            Console.WriteLine("warm");
            if (Console.ReadLine() != "go") throw new InvalidDataException();
            Run(scan, list, expected, count);
            Console.WriteLine("done");
            if (Console.ReadLine() != "probe") throw new InvalidDataException();
            long before = GC.GetAllocatedBytesForCurrentThread();
            Run(scan, list, expected, 4096);
            Console.WriteLine(GC.GetAllocatedBytesForCurrentThread() - before);
        }
    }

    static void Run(Scan scan, IReadOnlyList<HttpField> fields, HttpField? expected, int count)
    {
        for (int i = 0; i < count; i++)
            if (!scan(fields, out var found) || found != expected)
                throw new InvalidDataException("wrong condition");
    }
}
