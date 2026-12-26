using System.Buffers.Text;
using System.Diagnostics;
using System.Text;
using Http11;

sealed class ServerProbe(byte[] input, int readSize) : TestConnection(input, readSize)
{
    public static void Run()
    {
        Measure("empty", 0, 64);
        Measure("fixed3", 3, 1);
        Measure("fixed3", 3, 64);
        Measure("fixed4096", 4096, 1);
        Measure("split3", 3, 1, split: true);
        Measure("chunked3", 3, 64, chunked: true);
        Measure("retained3", 3, 64, retained: true);
    }

    static void Measure(string name, int size, int batch, bool split = false, bool chunked = false, bool retained = false)
    {
        string framing = chunked ? "Transfer-Encoding: chunked" : $"Content-Length: {size}";
        string head = $"POST /echo HTTP/1.1\r\nHost: example.org\r\n{framing}\r\n\r\n";
        string[] bodies = [new('a', size), new('B', size)];
        byte[][] expected = [Encoding.ASCII.GetBytes(bodies[0]), Encoding.ASCII.GetBytes(bodies[1])];
        byte[] length = Encoding.ASCII.GetBytes($"Content-Length: {size}\r\n\r\n");

        ServerProbe Peer(int first)
        {
            var wire = new StringBuilder();
            for (int i = 0; i < batch; i++)
            {
                string body = bodies[(first + i) & 1];
                wire.Append(head).Append(chunked ? $"{size:x}\r\n{body}\r\n0\r\n\r\n" : body);
            }
            return new ServerProbe(Encoding.ASCII.GetBytes(wire.ToString()), split ? head.Length + 1 : int.MaxValue);
        }

        using var even = Peer(0);
        using var odd = Peer(1);
        int phase = 0, calls = 0;
        ReadOnlyMemory<byte> kept = default;
        void CheckBody(ReadOnlySpan<byte> body)
        {
            if (!body.SequenceEqual(expected[(phase + calls) & 1])) throw new InvalidDataException("Request body");
            calls++;
        }

        Endpoint route = retained
            ? Endpoint.Buffered("POST", "/echo", HeaderProjection.None, (req, _) =>
            {
                if (kept.IsEmpty) kept = req.Body;
                CheckBody(req.Body.Span);
                return new(new HttpResponse(200, req.Body));
            })
            : Endpoint.Borrowed("POST", "/echo", EndpointField.None, req =>
            {
                CheckBody(req.Body);
                return req.Echo();
            });
        var plan = new EndpointPlan(new() { MaxRequests = batch }, [route]);

        void Exchange()
        {
            var peer = phase == 0 ? even : odd;
            peer.Reset();
            calls = 0;
            var pending = plan.ServeConnectionAsync(peer);
            if (!pending.IsCompleted) throw new InvalidOperationException("Expected synchronous completion");
            pending.GetAwaiter().GetResult();
            if (calls != batch) throw new InvalidDataException("Callback count");
            var rest = peer.output.WrittenSpan;
            for (int i = 0; i < batch; i++)
            {
                var prefix = "HTTP/1.1 200 OK\r\nDate: "u8;
                if (!rest.StartsWith(prefix) ||
                    !Utf8Parser.TryParse(rest[prefix.Length..], out DateTimeOffset _, out int n, 'R') || n != 29)
                    throw new InvalidDataException("Status or date");
                rest = rest[(prefix.Length + n)..];
                var close = i + 1 == batch ? "\r\nConnection: close\r\n"u8 : "\r\n"u8;
                if (!rest.StartsWith(close) || !rest[close.Length..].StartsWith(length))
                    throw new InvalidDataException("Response framing");
                rest = rest[(close.Length + length.Length)..];
                if (!rest.StartsWith(expected[(phase + i) & 1])) throw new InvalidDataException("Echo bytes");
                rest = rest[size..];
            }
            if (!rest.IsEmpty) throw new InvalidDataException("Unexpected response suffix");
            phase ^= 1;
        }

        const int count = 16384;
        for (int i = 0; i < 2048; i += batch) Exchange();
        if (retained && !kept.Span.SequenceEqual(expected[0])) throw new InvalidDataException("Warmup retention");
        Meter.Wait("ready");
        long before = GC.GetAllocatedBytesForCurrentThread();
        long start = Stopwatch.GetTimestamp();
        for (int i = 0; i < count; i += batch) Exchange();
        long elapsed = Stopwatch.GetTimestamp() - start;
        long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
        Meter.Wait("done");
        long ns = (long)(elapsed * (1_000_000_000.0 / Stopwatch.Frequency));
        if (retained && !kept.Span.SequenceEqual(expected[0])) throw new InvalidDataException("Body retention");
        Console.WriteLine($"server,{name},{batch},{count},{bytes},{ns}");
    }
}
