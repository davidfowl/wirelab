using System.Runtime.InteropServices;
using System.Text;
using Http11;

sealed class AsyncResponseChecks(byte[] input, bool pause = false) : TestConnection(input)
{
    static readonly TimeSpan TimeoutLimit = TimeSpan.FromSeconds(5);
    readonly TaskCompletionSource blocked = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly TaskCompletionSource release = new(TaskCreationOptions.RunContinuationsAsynchronously);
    ReadOnlyMemory<byte> pausedBytes;
    bool reusedSuffix;
    int writes, requests;

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
    {
        if (++writes == 2 && pause)
        {
            pausedBytes = bytes;
            var snapshot = bytes.ToArray();
            blocked.SetResult();
            await release.Task;
            if (!bytes.Span.SequenceEqual(snapshot)) throw new InvalidDataException("Write lease expired early");
        }
        if (pause && writes == 4) reusedSuffix = bytes.Equals(pausedBytes[^2..]);
        await base.WriteAsync(bytes, token);
    }

    static byte[] Input(string method = "GET", bool offer = false) => Encoding.ASCII.GetBytes(
        $"{method} / HTTP/1.1\r\nHost: localhost\r\n" + (offer ? "Connection: TE\r\nTE: trailers\r\n" : "") +
        "\r\nGET /next HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n");

    Task Serve(HttpResponse response, CancellationToken stop = default) =>
        HttpServer.ServeConnectionAsync(this, new ServerOptions(), (request, _) =>
        {
            requests++;
            return ValueTask.FromResult(request.Path == "/" ? response : new HttpResponse(204));
        }, stop);

    string Wire => Encoding.Latin1.GetString(output.WrittenSpan);

    static async Task Framing(string method, int? count, bool offer, string expected, bool trailer = true)
    {
        using var stream = new AsyncResponseChecks(Input(method, offer));
        HttpResponseBody saved = null;
        var reply = HttpResponse.Stream(async (body, token) =>
        {
            saved = body;
            await Task.Yield();
            token.ThrowIfCancellationRequested();
            await body.WriteAsync("a"u8.ToArray());
            await body.WriteAsync(ReadOnlyMemory<byte>.Empty);
            await body.WriteAsync(2, bytes => { "\r\n"u8.CopyTo(bytes); return 2; });
        }, count);
        if (trailer) reply.Trailers.Add(new("X-End", "yes"));
        await stream.Serve(reply);
        string wire = stream.Wire;
        if (!wire.StartsWith("HTTP/1.1 200 OK\r\nDate: ") ||
            !wire.Contains("\r\n" + expected + "HTTP/1.1 204 ") || stream.requests != 2 ||
            (saved != null) != (method == "GET"))
            throw new InvalidDataException(wire);
        if (saved != null)
        {
            try { await saved.WriteAsync("late"u8.ToArray()); }
            catch (ObjectDisposedException) { return; }
            throw new InvalidDataException("A retained writer outlived its response");
        }
    }

    static async Task Failure(int? length, AsyncResponseBodyWriter producer, string expected)
    {
        using var stream = new AsyncResponseChecks(Input());
        try { await stream.Serve(HttpResponse.Stream(producer, length)); }
        catch (IOException)
        {
            string wire = stream.Wire;
            if (stream.requests == 1 && wire.StartsWith("HTTP/1.1 200 ") &&
                wire[(wire.IndexOf("\r\n\r\n", StringComparison.Ordinal) + 4)..] == expected) return;
            throw new InvalidDataException(wire);
        }
        throw new InvalidDataException("Accepted a failed producer");
    }

    // Count actual distinct pool arrays while all transports still own the size line.
    public static async Task MeasurePrefixes()
    {
        byte[] input = "GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8.ToArray();
        byte[] payload = "abcdefghijk"u8.ToArray();
        var reply = HttpResponse.Stream((body, _) => body.WriteAsync(payload));
        var peers = Enumerable.Range(0, 1000).Select(_ => new AsyncResponseChecks(input, pause: true)).ToArray();
        var sessions = peers.Select(peer => peer.Serve(reply)).ToArray();
        var arrays = new HashSet<byte[]>();
        try
        {
            await Task.WhenAll(peers.Select(peer => peer.blocked.Task)).WaitAsync(TimeoutLimit);
            foreach (var peer in peers)
            {
                var prefix = peer.pausedBytes;
                if (!prefix.Span.SequenceEqual("b\r\n"u8) ||
                    !MemoryMarshal.TryGetArray(prefix, out var line) || !arrays.Add(line.Array))
                    throw new InvalidDataException("Missing or shared prefix");
            }
            if (sessions.Any(task => task.IsCompleted)) throw new InvalidDataException("Missing backpressure");
            Console.WriteLine($"{arrays.Count} held prefixes, {arrays.Sum(a => a.Length)} bytes of array capacity");
        }
        finally
        {
            foreach (var peer in peers) peer.release.TrySetResult();
            await Task.WhenAll(sessions).WaitAsync(TimeoutLimit);
        }
        const string expected = "Connection: close\r\nTransfer-Encoding: chunked\r\n\r\nb\r\nabcdefghijk\r\n0\r\n\r\n";
        foreach (var peer in peers)
        {
            if (!peer.reusedSuffix || !ResponseWriterChecks.Reply(peer.output.WrittenSpan, false, expected).IsEmpty)
                throw new InvalidDataException("Incorrect borrowed chunk");
            peer.Dispose();
        }
    }

    // #296. RFC 9112 §7.1. The first borrowed chunk needs only a size
    // line. Its CRLF frames the payload again before a generated chunk grows the buffer.
    static async Task BorrowedPrefix(bool cancel)
    {
        using var stream = new AsyncResponseChecks("GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8.ToArray(), pause: true);
        using var stop = new CancellationTokenSource();
        var run = stream.Serve(HttpResponse.Stream(async (body, _) =>
        {
            await body.WriteAsync("abcdefghijk"u8.ToArray());
            await body.WriteAsync(16, bytes => { bytes.Fill((byte)'x'); return bytes.Length; });
            await body.WriteAsync("!"u8.ToArray());
        }), stop.Token);
        await stream.blocked.Task.WaitAsync(TimeoutLimit);
        if (cancel) stop.Cancel();
        var prefix = stream.pausedBytes;
        bool held = !run.IsCompleted && stream.writes == 2 && prefix.Span.SequenceEqual("b\r\n"u8);
        int capacity = MemoryMarshal.TryGetArray(prefix, out var line) ? line.Array.Length : 0;
        stream.release.SetResult();
        try { await run.WaitAsync(TimeoutLimit); }
        catch (OperationCanceledException) when (cancel) { }
        if (!held || capacity is < 3 or > 16)
            throw new InvalidDataException($"Expected a pending three-byte size line in at most 16 bytes, got {capacity}");
        const string head = "Connection: close\r\nTransfer-Encoding: chunked\r\n\r\n";
        const string chunks = "b\r\nabcdefghijk\r\n10\r\nxxxxxxxxxxxxxxxx\r\n1\r\n!\r\n0\r\n\r\n";
        if (run.IsCompletedSuccessfully == cancel || stream.reusedSuffix == cancel ||
            !ResponseWriterChecks.Reply(stream.output.WrittenSpan, false, cancel ? head : head + chunks).IsEmpty)
            throw new InvalidDataException("Unexpected borrowed chunk suffix or response");
    }

    static async Task Pause(bool cancel, bool overlap, bool abandoned)
    {
        using var stream = new AsyncResponseChecks(Input(), pause: true);
        using var stop = new CancellationTokenSource();
        bool resumed = false;
        var run = stream.Serve(HttpResponse.Stream(async (body, _) =>
        {
            var pending = body.WriteAsync(3, b => { b.Fill(65); return b.Length; });
            if (abandoned) return;
            if (overlap)
            {
                try { await body.WriteAsync("more"u8.ToArray()); }
                catch (InvalidOperationException) { }
            }
            await pending;
            resumed = true;
        }), stop.Token);
        await stream.blocked.Task.WaitAsync(TimeoutLimit);
        if (cancel) stop.Cancel();
        if (resumed || run.IsCompleted || stream.requests != 1 || stream.writes != 2)
            throw new InvalidDataException("Missing transport backpressure");
        stream.release.SetResult();
        try { await run.WaitAsync(TimeoutLimit); }
        catch (OperationCanceledException) when (cancel) { }
        catch (IOException) when (overlap || abandoned) { }
        bool complete = !(cancel || overlap || abandoned);
        if (run.IsCompletedSuccessfully != complete || stream.requests != (complete ? 2 : 1) ||
            stream.Wire.Contains("0\r\n\r\nHTTP/1.1 204 ") != complete)
            throw new InvalidDataException(stream.Wire);
    }

    public static async Task Check()
    {
        await Framing("GET", 3, false, "Content-Length: 3\r\n\r\na\r\n");
        await Framing("HEAD", 3, true, "Content-Length: 3\r\n\r\n");
        await Framing("HEAD", null, true, "\r\n");
        const string chunks = "1\r\na\r\n2\r\n\r\n\r\n0\r\n";
        await Framing("GET", null, false, "Transfer-Encoding: chunked\r\n\r\n" + chunks + "\r\n");
        await Framing("GET", null, true, "Transfer-Encoding: chunked\r\n\r\n" + chunks + "\r\n", false);
        foreach (int? size in new int?[] { 3, null })
            await Framing("GET", size, true, "Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n" + chunks + "X-End: yes\r\n\r\n");
        foreach (int status in new[] { 204, 205, 304 })
        {
            using var stream = new AsyncResponseChecks(Input());
            bool called = false;
            await stream.Serve(HttpResponse.Stream((_, _) => { called = true; return default; }, statusCode: status));
            if (called || stream.requests != 1 || !stream.Wire.StartsWith("HTTP/1.1 500 "))
                throw new InvalidDataException(stream.Wire);
        }
        await Failure(2, (body, _) => body.WriteAsync("a"u8.ToArray()), "a");
        await Failure(2, (body, _) => body.WriteAsync("abc"u8.ToArray()), "");
        await Failure(null, (body, _) => body.WriteAsync(3, _ => 1), "");
        await Failure(null, async (body, _) =>
        {
            await body.WriteAsync("ab"u8.ToArray());
            throw new Exception("producer failed");
        }, "2\r\nab\r\n");
        await BorrowedPrefix(false);
        await BorrowedPrefix(true);
        await Pause(false, false, false);
        await Pause(true, false, false);
        await Pause(false, true, false);
        await Pause(false, false, true);
        Console.WriteLine("Async response framing, cancellation, ownership and failure checks passed");
    }
}
