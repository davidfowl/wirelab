using System.Runtime;
using System.Text;
using Http11;

// All peers stay rooted across all snapshots, even if only a subset is active.
static class Live
{
    const int Maximum = 2048;

    readonly record struct Snapshot(long Index, long Managed, long Heap, long Fragmented, long Committed)
    {
        public static Snapshot Collect()
        {
            GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true, compacting: true);
            GC.WaitForPendingFinalizers();
            GC.Collect(GC.MaxGeneration, GCCollectionMode.Forced, blocking: true, compacting: true);
            long managed = GC.GetTotalMemory(false);
            var gc = GC.GetGCMemoryInfo(GCKind.FullBlocking);
            if (!gc.Compacted || gc.Concurrent || gc.Generation != GC.MaxGeneration)
                throw new InvalidOperationException("Expected a compacting full collection");
            return new(gc.Index, managed, gc.HeapSizeBytes, gc.FragmentedBytes, gc.TotalCommittedBytes);
        }

        public void Print(string phase) =>
            Console.WriteLine($"{phase},{Index},{Managed},{Heap},{Fragmented},{Committed}");
    }

    static void Main(string[] args)
    {
        if (!GCSettings.IsServerGC || Environment.ProcessorCount != 2)
            throw new InvalidOperationException("Run with server GC and DOTNET_PROCESSOR_COUNT=2");
        if (args is not [var name, var count, "heap" or "pool"]) throw new ArgumentException();
        int n = int.Parse(count);
        if (n is not (0 or 256 or Maximum)) throw new ArgumentOutOfRangeException(nameof(n));
        int size = name switch
        {
            "empty" => 0,
            "fixed3" or "split3" or "chunked3" => 3,
            "fixed4096" or "retained4096" => 4096,
            "fixed8140" => 8140,
            _ => throw new ArgumentException()
        };
        bool chunked = name == "chunked3";
        string field = chunked ? "Transfer-Encoding: chunked" : $"Content-Length: {size}";
        string head = $"POST / HTTP/1.1\r\nHost: a\r\n{field}\r\n\r\n";
        string body = new('x', size);
        byte[] input = Encoding.ASCII.GetBytes(head + (chunked ? $"3\r\n{body}\r\n0\r\n\r\n" : body));
        byte[] expected = Encoding.ASCII.GetBytes(body);
        byte[] framing = Encoding.ASCII.GetBytes($"\r\nConnection: close\r\nContent-Length: {size}\r\n\r\n");
        int width = name == "split3" ? head.Length + 1 : int.MaxValue;
        int calls = 0;
        void CheckBody(ReadOnlySpan<byte> bytes)
        {
            if (!bytes.SequenceEqual(expected)) throw new InvalidDataException("Request bytes");
            calls++;
        }

        Endpoint endpoint = name == "retained4096"
            ? Endpoint.Buffered("POST", "/", HeaderProjection.None, (req, _) =>
            {
                CheckBody(req.Body.Span);
                return new(new HttpResponse(200, req.Body));
            })
            : Endpoint.Borrowed("POST", "/", EndpointField.None, req =>
            {
                CheckBody(req.Body);
                return req.Echo();
            });
        // A chunked request reserves the configured bound, even on a small body.
        const int limit = 8192;
        int charge = chunked ? limit : size;
        var budget = new RequestBodyBudget(Maximum * limit);
        var plan = new EndpointPlan(new() { MaxRequests = 1, MaxBodyBytes = limit, BodyBudget = budget }, [endpoint]);
        var peers = new Peer[Maximum];
        for (int i = 0; i < Maximum; i++) peers[i] = new Peer(input, width, expected, framing);
        for (int i = 0; i < 16; i++)
        {
            using var warm = new Peer(input, width, expected, framing);
            warm.Start(plan);
            warm.Finish();
        }
        if (calls != 16 || budget.Available != budget.Capacity) throw new InvalidDataException("Warmup");
        calls = 0;

        // The pool event listener allocates. Never run it in a heap sample.
        using var meter = args[2] == "pool" ? new PoolMeter() : null;
        var ready = meter == null ? Snapshot.Collect() : default;
        for (int i = 0; i < n; i++) peers[i].Start(plan);
        meter?.Sample();
        var held = meter == null ? Snapshot.Collect() : default;
        if (calls != n || budget.Available != budget.Capacity - n * charge)
            throw new InvalidDataException("Held budget or callbacks");
        for (int i = n - 1; i >= 0; i--)
        {
            peers[i].Finish();
            if (budget.Available != budget.Capacity - i * charge)
                throw new InvalidDataException("Refund");
        }
        if (calls != n) throw new InvalidDataException("Repeated callback");
        if (meter != null) meter.Finish();
        else
        {
            var released = Snapshot.Collect();
            ready.Print("ready");
            held.Print("held");
            released.Print("released");
        }
        GC.KeepAlive(plan);
        GC.KeepAlive(peers);
    }
}
