#nullable enable
using System.Buffers;
using System.Text;
using Http11;

// #54. The token sample, destination access and handler return are different
// events. Socket silence alone cannot identify which one won cancellation.
static class ReadPublicationChecks
{
    enum Cut { Fixed, Chunk, Trailers }
    enum Signal { Live, Before, Pending, Destination, Published }
    const string Head = "POST /first HTTP/1.1\r\nHost: a\r\n";
    const string Chunked = Head + "Transfer-Encoding: chunked\r\n\r\n3\r\n";
    const string End = "\r\n0\r\nX-End: yes\r\n\r\n";
    const string Next = "GET /next HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n";

    sealed class Destination(CancellationTokenSource? cancel) : MemoryManager<byte>
    {
        public readonly byte[] Bytes = "???"u8.ToArray();
        // MemoryManager.Memory would invoke GetSpan while constructing the test.
        public Memory<byte> Window => CreateMemory(Bytes.Length);
        public int Accesses;
        public override Span<byte> GetSpan()
        {
            Accesses++;
            cancel?.Cancel();
            return Bytes;
        }
        public override MemoryHandle Pin(int elementIndex = 0) => throw new NotSupportedException();
        public override void Unpin() { }
        protected override void Dispose(bool disposing) { }
    }

    sealed class Peer(string prefix, string suffix, bool split)
        : TestConnection(Encoding.ASCII.GetBytes(split ? prefix : prefix + suffix + Next))
    {
        public readonly TaskCompletionSource Waiting = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Return = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public int Reads, Writes;
        public string Output => Encoding.ASCII.GetString(output.WrittenSpan);
        public override async ValueTask<int> ReadAsync(Memory<byte> bytes, CancellationToken token = default)
        {
            if (++Reads == 1) return Read(bytes.Span);
            if (!split || Reads != 2) throw new InvalidDataException("Extra transport read");
            Waiting.SetResult();
            await Return.Task;
            return Encoding.ASCII.GetBytes(suffix + Next, bytes.Span);
        }
        public override ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
        {
            Writes++;
            return base.WriteAsync(bytes, CancellationToken.None);
        }
    }

    static void Require(bool ok, string reason)
    {
        if (!ok) throw new InvalidDataException(reason);
    }

    static async Task Run(Cut cut, bool split, Signal signal)
    {
        var (prefix, suffix) = cut switch
        {
            Cut.Fixed => (Head + "Content-Length: 3\r\n\r\na", "bc"),
            Cut.Chunk => (Chunked + "a", "bc" + End),
            _ => (Chunked + "abc" + End[..^1], End[^1..])
        };
        using var peer = new Peer(prefix, suffix, split);
        using var stop = new CancellationTokenSource();
        using var destination = new Destination(signal == Signal.Destination ? stop : null);
        var metrics = new ServerMetrics();
        bool live = signal == Signal.Live;
        bool granted = signal is not (Signal.Before or Signal.Pending);
        var calls = new List<string>();
        Task<HttpResponse>? application = null;

        ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken token)
        {
            calls.Add(request.Target);
            if (request.Target == "/next") return ValueTask.FromResult(new HttpResponse(204));
            application = Consume(body);
            return new(application);
        }

        async Task<HttpResponse> Consume(HttpRequestBody body)
        {
            var first = new byte[cut == Cut.Trailers ? 3 : 1];
            Require(await body.ReadAsync(first) == first.Length, "Wrong prefix length");
            if (signal == Signal.Before) stop.Cancel();
            int? result = null;
            try { result = await body.ReadAsync(destination.Window); }
            catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
            if (signal == Signal.Published) stop.Cancel();
            Require(first.AsSpan().SequenceEqual(cut == Cut.Trailers ? "abc"u8 : "a"u8), "Changed prefix");
            bool copied = granted && cut != Cut.Trailers;
            Require(destination.Bytes.AsSpan().SequenceEqual(copied ? "bc?"u8 : "???"u8), "Wrong destination");
            Require(destination.Accesses == (copied ? 1 : 0), "Unexpected destination access");
            Require(result == (granted ? (copied ? 2 : 0) : (int?)null), "Wrong publication");
            // RFC 9112 §7.1. Even the final chunk data still needs a terminator.
            bool complete = granted && cut != Cut.Chunk;
            Require(body.IsComplete == complete, "Wrong message boundary");
            if (!complete)
            {
                try { _ = body.Trailers; throw new InvalidDataException("Premature trailers"); }
                catch (InvalidOperationException) { }
            }
            if (live && cut == Cut.Chunk) await body.DrainAsync();
            if (complete || live)
                Require(cut == Cut.Fixed ? body.Trailers.Count == 0 :
                    body.Trailers is [{ Name: "x-end", Value: "yes" }], "Wrong trailers");
            // Try to answer even after cancellation. The host must refuse.
            return new HttpResponse(200);
        }

        var server = HttpServer.ServeConnectionAsync(peer, new ServerOptions { Metrics = metrics }, Handle, stop.Token);
        bool waits = split && signal != Signal.Before;
        if (waits)
        {
            await Task.WhenAny(peer.Waiting.Task, server);
            Require(peer.Waiting.Task.IsCompleted && !server.IsCompleted, "Missing pending read");
            if (signal == Signal.Pending) stop.Cancel();
            peer.Return.SetResult();
        }
        try { await server; Require(live, "Cancellation lost"); }
        catch (OperationCanceledException) when (!live && stop.IsCancellationRequested) { }
        // WaitAsync can stop waiting before the application resumes.
        await (application ?? throw new InvalidDataException("No handler"));
        Require(peer.Reads == (waits ? 2 : 1), "Wrong refill count");
        if (!live)
            Require(peer.Writes == 0 && calls is ["/first"], "Output or successor after cancellation");
        else
        {
            var replies = peer.Output.Split("HTTP/1.1 ");
            Require(calls is ["/first", "/next"] && replies is ["", var a, var b] &&
                a.StartsWith("200 OK\r\nDate: ") && a.EndsWith("\r\nContent-Length: 0\r\n\r\n") &&
                b.StartsWith("204 ") && b.EndsWith("\r\nConnection: close\r\n\r\n"), "Wrong live reply or reuse");
        }
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
        {
            int expected = live ? (outcome == ExchangeOutcome.Completed ? 2 : 0)
                                : (outcome == ExchangeOutcome.Cancelled ? 1 : 0);
            Require(metrics[outcome] == expected, $"Wrong {outcome} count");
        }
    }

    public static async Task Check()
    {
        int count = 0;
        foreach (var cut in Enum.GetValues<Cut>())
        foreach (bool split in new[] { false, true })
        foreach (var signal in Enum.GetValues<Signal>())
        {
            if (signal == Signal.Pending && !split || signal == Signal.Destination && cut == Cut.Trailers) continue;
            try { await Run(cut, split, signal).WaitAsync(TimeSpan.FromSeconds(5)); }
            catch (Exception e)
            {
                Console.Error.WriteLine($"{cut} {(split ? "split" : "inline")} {signal}: {e.Message}");
                Environment.ExitCode = 1;
            }
            count++;
        }
        if (Environment.ExitCode == 0) Console.WriteLine($"{count} read publication schedules passed.");
    }
}
