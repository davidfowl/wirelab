using System.Buffers.Text;
using System.Diagnostics;
using System.Text;
using Http11;

// One complete request per synchronous read, except split3. The same
// transport and route plan serve every batch, including warmup.
sealed class Probe(byte[] packet, byte[] body, int cut)
    : TestConnection(Enumerable.Repeat(packet, Probe.Batch).SelectMany(p => p).ToArray())
{
    const int Batch = 64;
    static readonly string[] Cases = ["fixed3", "fixed4096", "chunked3", "chunked4096", "many128", "split3"];
    readonly byte[] framing = Encoding.ASCII.GetBytes($"Content-Length: {body.Length}\r\n\r\n");
    int reads, calls;

    static Probe Create(string name)
    {
        if (!Cases.Contains(name)) throw new ArgumentException("Unknown upload case");
        bool fixedBody = name.StartsWith("fixed", StringComparison.Ordinal);
        byte[] body = name.EndsWith('3') ? "abc"u8.ToArray() : Enumerable.Range(0, 4096).Select(i => (byte)(i % 256)).ToArray();
        string framing = fixedBody ? $"Content-Length: {body.Length}" : "Transfer-Encoding: chunked";
        using var wire = new MemoryStream();
        wire.Write(Encoding.ASCII.GetBytes("POST /echo HTTP/1.1\r\nHost: example.org\r\n" +
            $"X-Trace: one\r\nx-trace: two\r\n{framing}\r\n\r\n"));
        int cut = 0;
        if (fixedBody) wire.Write(body);
        else
        {
            int size = name == "many128" ? 32 : body.Length;
            var prefix = Encoding.ASCII.GetBytes($"{size:x}\r\n");
            if (name == "split3") cut = (int)wire.Length + prefix.Length + 1;
            for (int i = 0; i < body.Length; i += size)
            {
                wire.Write(prefix);
                wire.Write(body.AsSpan(i, size));
                wire.Write("\r\n"u8);
            }
            wire.Write("0\r\n\r\n"u8);
        }
        return new Probe(wire.ToArray(), body, cut);
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        int size = cut == 0 ? packet.Length : (reads & 1) == 0 ? cut : packet.Length - cut;
        reads++;
        return base.ReadAsync(buffer[..size], token);
    }

    BorrowedReply Echo(BorrowedRequest request)
    {
        if (request.SelectedHeaders is not [{ Value: "one" }, { Value: "two" }] ||
            !request.Trailers.IsEmpty || !request.Body.SequenceEqual(body)) throw new InvalidDataException("Request");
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
                if (!bytes.StartsWith(close) || !bytes[close.Length..].StartsWith(framing) ||
                    !bytes[(close.Length + framing.Length)..].StartsWith(body)) throw new InvalidDataException("Echo");
                bytes = bytes[(close.Length + framing.Length + body.Length)..];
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
