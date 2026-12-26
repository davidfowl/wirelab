using Http11;
using System.Reflection;
using System.Runtime;
using System.Runtime.CompilerServices;
using System.Text;

// One preallocated peer. Setup, input generation and the route table are outside
// the allocation interval. The ordinary server owns parsing through the last write.
sealed class Probe(byte[] input) : TestConnection(input)
{
    static readonly HttpResponse Reply = new(204);

    public static void Run()
    {
        if (!GCSettings.IsServerGC) throw new InvalidOperationException("Expected server GC");
        var wire = typeof(HttpServer).Assembly.GetType("Wire", throwOnError: true);
        foreach (var name in new[] { "Session", "DispatchAsync" })
        {
            var method = wire.GetMethod(name, BindingFlags.Instance | BindingFlags.NonPublic);
            var type = method.GetCustomAttribute<AsyncStateMachineAttribute>().StateMachineType;
            if (!type.IsValueType) throw new InvalidOperationException("Expected Release async state");
            var size = typeof(Unsafe).GetMethod(nameof(Unsafe.SizeOf)).MakeGenericMethod(type).Invoke(null, null);
            Console.WriteLine($"state,{name},0,1,{size}");
        }
        // Measure only the object, including its header, independently of any
        // constructor allocations. These objects never serve a request.
        var keep = new object[256];
        for (int run = 0; run < 2; run++)
        {
            long start = GC.GetAllocatedBytesForCurrentThread();
            for (int i = 0; i < keep.Length; i++) keep[i] = RuntimeHelpers.GetUninitializedObject(wire);
            long total = GC.GetAllocatedBytesForCurrentThread() - start;
            if (run == 1) Console.WriteLine($"object,Wire,0,{keep.Length},{total}");
        }
        GC.KeepAlive(keep);
        foreach (int batch in new[] { 1, 64 })
        foreach (string mode in new[] { "absent", "empty", "one", "large", "two", "retained", "general" })
            Measure(mode, batch);
    }

    static void Measure(string mode, int batch)
    {
        string trace = mode switch { "empty" => "", "large" => new string('x', 4096), _ => "abcdefghijklmnop" };
        string alternate = trace.ToUpperInvariant();
        string Expected(int i) => i % 2 == 0 ? trace : alternate;
        var wire = new StringBuilder();
        for (int i = 0; i < batch; i++)
        {
            wire.Append("POST /echo HTTP/1.1\r\nHost: example.org\r\n");
            if (mode != "absent") wire.Append("X-Trace: ").Append(Expected(i)).Append("\r\n");
            if (mode == "two") wire.Append("x-trace: two\r\n");
            wire.Append("Content-Length: 3\r\n\r\nabc");
        }
        using var peer = new Probe(Encoding.ASCII.GetBytes(wire.ToString()));
        var options = new ServerOptions { MaxRequests = batch };
        var kept = new IReadOnlyList<HttpField>[batch];
        int calls = 0;
        var key = EndpointField.Optional("X-Trace");
        if (mode == "two") key = EndpointField.Many("X-Trace");
        var plan = new EndpointPlan(options, [mode == "retained"
            ? Endpoint.Buffered("POST", "/echo", HeaderProjection.Select("X-Trace"), (req, _) =>
            {
                kept[calls++] = req.SelectedHeaders;
                return new(Reply);
            })
            : Endpoint.Borrowed("POST", "/echo", key, req =>
            {
                var expected = Expected(calls++);
                if (!req.Body.SequenceEqual("abc"u8)) throw new InvalidDataException("Wrong body");
                if (mode == "two")
                {
                    if (req.SelectedHeaders is not [{ Name: "x-trace", Value: var first }, { Name: "x-trace", Value: "two" }] ||
                        first != expected) throw new InvalidDataException("Wrong repeated fields");
                }
                else if (req.SingleValue != (mode == "absent" ? null : expected))
                    throw new InvalidDataException("Wrong borrowed field");
                return Reply;
            })]);
        RequestHandler general = (req, _) =>
        {
            kept[calls++] = req.Headers;
            return new(Reply);
        };

        void Serve(int requests)
        {
            for (int i = 0; i < requests; i += batch)
            {
                calls = 0;
                peer.Reset();
                var task = mode == "general" ? HttpServer.ServeConnectionAsync(peer, options, general)
                                             : plan.ServeConnectionAsync(peer);
                if (!task.IsCompleted) throw new InvalidOperationException("Expected inline completion");
                task.GetAwaiter().GetResult();
                if (calls != batch) throw new InvalidDataException("Wrong callback count");
                var replies = peer.output.WrittenSpan;
                for (int j = 0; j < batch; j++)
                {
                    int end = replies.IndexOf("\r\n\r\n"u8);
                    if (end < 0 || !replies.StartsWith("HTTP/1.1 204 "u8))
                        throw new InvalidDataException("Missing 204");
                    replies = replies[(end + 4)..];
                    if (mode is "retained" or "general")
                    {
                        int index = mode == "retained" ? 0 : 1;
                        if (kept[j].Count != (index == 0 ? 1 : 3) || kept[j][index] != new HttpField("x-trace", Expected(j)))
                            throw new InvalidDataException("Later request changed a retained field");
                    }
                }
                if (!replies.IsEmpty) throw new InvalidDataException("Unexpected response bytes");
            }
        }
        Serve(128);
        const int count = 1024;
        long before = GC.GetAllocatedBytesForCurrentThread();
        Serve(count);
        long bytes = GC.GetAllocatedBytesForCurrentThread() - before;
        Console.WriteLine($"exchange,{mode},{batch},{count},{bytes}");
    }
}
