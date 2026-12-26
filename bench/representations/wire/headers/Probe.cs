#nullable enable
using System.Buffers.Text;
using System.Diagnostics;
using System.Reflection;
using System.Text;
using Http11;

sealed class Probe(byte[] input, int cut) : TestConnection(input)
{
    const int Batch = 64;
    static readonly string[] Cases = ["fixed", "lower", "mixed", "ignored", "wide", "split", "chunked"];
    static ReadOnlySpan<byte> Body => "abc"u8;
    static ReadOnlySpan<byte> Framing => "Content-Length: 3\r\n\r\n"u8;
    readonly int size = input.Length / Batch;
    int reads, calls;

    static Probe Create(string name)
    {
        if (!Cases.Contains(name)) throw new ArgumentException("Unknown header case");
        string[] names = ["Content-Length", "content-length", "CONTENT-LENGTH", "cOnTeNt-LeNgTh"];
        string extra = name switch
        {
            "ignored" => string.Concat(Enumerable.Repeat("X-Other: abcdefghijklmnop\r\n", 32)),
            "wide" => $"X-Pad: {new string('x', 4096)}\r\n",
            _ => ""
        };
        string head = "POST /echo HTTP/1.1\r\nHost: example.org\r\n" + extra + "X-Trace: one\r\nx-trace: two\r\n";
        var input = new StringBuilder();
        for (int i = 0; i < Batch; i++)
        {
            string field = name switch
            {
                "mixed" => names[i % names.Length],
                "lower" => names[1],
                _ => names[0]
            };
            input.Append(head).Append(name == "chunked"
                ? "Transfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n"
                : $"{field}: 3\r\n\r\nabc");
        }
        // Every spelling has the same width. Split between CR and LF on the field line.
        int cut = name == "split" ? head.Length + "Content-Length: 3\r".Length : 0;
        return new Probe(Encoding.ASCII.GetBytes(input.ToString()), cut);
    }

    delegate string? Lookup(ReadOnlySpan<byte> name);

    // Bind the exact classifier in this build. No incoming requests use reflection.
    static void CheckSpelling()
    {
        var lookup = typeof(Endpoint).Assembly.GetType("Wire")!
            .GetMethod("ProtocolName", BindingFlags.NonPublic | BindingFlags.Static)!.CreateDelegate<Lookup>();
        void Verify(ReadOnlySpan<byte> name)
        {
            var expected = Ascii.EqualsIgnoreCase(name, "content-length"u8) ? "content-length" : null;
            if (lookup(name) != expected) throw new InvalidDataException("Content-Length classification");
        }

        var lower = "content-length"u8;
        Span<byte> name = stackalloc byte[lower.Length];
        for (int i = 0; i < lower.Length; i++)
        {
            lower.CopyTo(name);
            for (int value = 0; value <= byte.MaxValue; value++)
            {
                name[i] = (byte)value;
                Verify(name);
            }
        }
        for (int mask = 0; mask < 1 << 13; mask++)
        {
            int bit = 1;
            for (int i = 0; i < lower.Length; i++)
            {
                name[i] = lower[i];
                if (name[i] == '-') continue;
                if ((mask & bit) != 0) name[i] = "CONTENT-LENGTH"u8[i];
                bit <<= 1;
            }
            Verify(name);
        }
        Console.WriteLine("Content-Length spellings passed");
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        int limit = cut == 0 ? size : (reads & 1) == 0 ? cut : size - cut;
        reads++;
        return base.ReadAsync(buffer[..limit], token);
    }

    BorrowedReply Echo(BorrowedRequest request)
    {
        if (request.SelectedHeaders is not [{ Value: "one" }, { Value: "two" }] ||
            !request.Trailers.IsEmpty || !request.Body.SequenceEqual(Body)) throw new InvalidDataException("Request");
        calls++;
        return request.Echo();
    }

    void Repeat(EndpointPlan plan, int count)
    {
        for (int n = 0; n < count; n += Batch)
        {
            Reset();
            reads = calls = 0;
            var task = plan.ServeConnectionAsync(this);
            if (!task.IsCompleted) throw new InvalidOperationException("Expected synchronous completion");
            task.GetAwaiter().GetResult();
            if (calls != Batch || reads != Batch * (cut == 0 ? 1 : 2)) throw new InvalidDataException("Exchange count");
            var bytes = output.WrittenSpan;
            for (int i = 0; i < Batch; i++)
            {
                var start = "HTTP/1.1 200 OK\r\nDate: "u8;
                if (!bytes.StartsWith(start) ||
                    !Utf8Parser.TryParse(bytes[start.Length..], out DateTimeOffset _, out int used, 'R') || used != 29)
                    throw new InvalidDataException("Status or date");
                bytes = bytes[(start.Length + used)..];
                var close = i + 1 == Batch ? "\r\nConnection: close\r\n"u8 : "\r\n"u8;
                if (!bytes.StartsWith(close) || !bytes[close.Length..].StartsWith(Framing) ||
                    !bytes[(close.Length + Framing.Length)..].StartsWith(Body)) throw new InvalidDataException("Echo");
                bytes = bytes[(close.Length + Framing.Length + Body.Length)..];
            }
            if (!bytes.IsEmpty) throw new InvalidDataException("Response suffix");
        }
    }

    static void Wait(string stage)
    {
        Console.WriteLine(stage);
        if (Console.ReadLine() == null) throw new EndOfStreamException();
    }

    static void Run(string name, int count, int batches = 1)
    {
        using var peer = Create(name);
        var plan = new EndpointPlan(new() { MaxRequests = Batch, MaxBodyBytes = 8192, MaxBufferedBodyBytes = 8192 },
            [Endpoint.Borrowed("POST", "/echo", EndpointField.Many("X-Trace"), peer.Echo, maxBodyBytes: 4096)],
            maxConcurrentRequests: 4);
        if (count == 0)
        {
            peer.Repeat(plan, 2 * Batch);
            Console.WriteLine($"{name} passed");
            return;
        }
        peer.Repeat(plan, 2048);
        for (int batch = 0; batch < batches; batch++)
        {
            Wait("ready");
            long before = GC.GetAllocatedBytesForCurrentThread();
            long start = Stopwatch.GetTimestamp();
            peer.Repeat(plan, count);
            long ticks = Stopwatch.GetTimestamp() - start;
            long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
            Wait("done");
            long ns = (long)(ticks * (1_000_000_000.0 / Stopwatch.Frequency));
            Console.WriteLine($"{name},{count},{bytes},{ns}");
        }
    }

    static void Main(string[] args)
    {
        if (args is ["--check"])
        {
            CheckSpelling();
            foreach (string name in Cases) Run(name, 0);
            return;
        }
        if (args.Length is < 1 or > 3) throw new ArgumentException("Expected CASE [count [batches]]");
        int count = args.Length >= 2 ? int.Parse(args[1]) : 16384;
        if (count <= 0 || count % Batch != 0) throw new ArgumentException("Expected a positive multiple of 64");
        int batches = args.Length == 3 ? int.Parse(args[2]) : 1;
        if (batches <= 0) throw new ArgumentException("Expected positive batches");
        Run(args[0], count, batches);
    }
}
