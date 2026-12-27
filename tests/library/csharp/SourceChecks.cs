using Http11;
using System.Net.Sockets;
using System.Text;

static class SourceChecks
{
    const string Ok = "HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n";
    const string Grant = "HTTP/1.1 103 Hints\r\n\r\nHTTP/1.1 100 Continue\r\n\r\n";
    const string Refusal = "HTTP/1.1 413 Final\r\nContent-Length: 2\r\n\r\nno";
    const string Start = "POST /echo HTTP/1.1\r\nHost: example.org\r\n";
    const string Chunks = "Transfer-Encoding: chunked\r\n\r\n";

    sealed class Peer(string reply) : TestConnection(Encoding.ASCII.GetBytes(reply))
    {
        internal string Sent => Encoding.Latin1.GetString(output.WrittenSpan);
        internal bool Reading;
        internal bool Matches(byte[] data) => output.WrittenSpan.SequenceEqual(data);
        public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;
        public override async ValueTask<int> ReadAsync(Memory<byte> data, CancellationToken token = default)
        {
            Reading = true;
            if (reply.Length == 0) await Task.Delay(Timeout.Infinite, token);
            return await base.ReadAsync(data, token);
        }
    }

    class Source(byte[] data, int width) : TestConnection(data, width)
    {
        internal int Reads, Consumed;
        internal bool Closed;
        protected override void Dispose(bool disposing) => Closed = true;
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            Reads++;
            int count = await base.ReadAsync(buffer, token);
            Consumed += count;
            return count;
        }
    }

    // "ab", then a byte now and then until the 100 byte limit.
    sealed class Slow() : Source("ab"u8.ToArray(), 8)
    {
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            if (await base.ReadAsync(buffer, token) is > 0 and var count) return count;
            await Task.Delay(50, token);
            buffer.Span[0] = (byte)'c';
            return 1;
        }
    }

    sealed class Pending(bool fail) : Source([], 1)
    {
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal CancellationToken Token { get; private set; }
        public override async ValueTask<int> ReadAsync(Memory<byte> data, CancellationToken token = default)
        {
            Token = token;
            await Release.Task;
            if (fail) throw new IOException("Source failed");
            data.Span[0] = 42;
            return 1;
        }
    }

    static ClientRequest Request(Stream source, int? length, bool expect = false) =>
        new("POST", "/echo") { Upload = new(source, length), ExpectContinue = expect };

    static async Task Reject<T>(ValueTask<ClientResponse> pending) where T : Exception
    {
        try { await pending.AsTask().WaitAsync(TimeSpan.FromSeconds(5)); }
        catch (T) { return; }
        throw new Exception($"Expected {typeof(T).Name}");
    }

    static async Task CheckPreflight()
    {
        var peer = new Peer(Grant + Refusal);
        await using var client = new ClientConnection(peer, "example.org", new() { MaxRequestBodyBytes = 3 });
        var source = new Source("abcd"u8.ToArray(), 1);
        foreach (var bad in new[] { Request(source, -1), Request(source, 4), Request(source, 0, true),
                                     Request(source, null) with { Method = "HEAD" } })
            await Reject<InvalidDataException>(client.SendAsync(bad));
        await Reject<ArgumentException>(client.SendAsync(Request(peer, 2)));
        await Reject<ArgumentException>(client.SendAsync(Request(source, 2) with { Body = "x"u8.ToArray() }));
        await Reject<ArgumentException>(client.DownloadAsync(Request(source, 2), source));
        if (!client.CanSend || peer.Sent != "" || source.Reads != 0) throw new Exception("Preflight touched I/O");
    }

    static async Task CheckRefusal()
    {
        foreach (int? length in new int?[] { null, 3 })
        {
            var peer = new Peer("HTTP/1.1 103 Hints\r\n\r\n" + Refusal);
            await using var client = new ClientConnection(peer, "example.org");
            var source = new Source("abc"u8.ToArray(), 1);
            var reply = await client.SendAsync(Request(source, length, true));
            if (source.Reads != 0 || source.Closed || client.CanSend || reply.StatusCode != 413 ||
                !reply.Body.Span.SequenceEqual("no"u8) || !peer.Sent.EndsWith("\r\n\r\n"))
                throw new Exception("Touched a refused upload");
        }
        foreach (string reply in new[] { Refusal, Ok, "" })
        {
            var peer = new Peer(reply);
            await using var client = new ClientConnection(peer, "example.org");
            var source = new Pending(reply == "");
            var pending = client.SendAsync(Request(source, 2));
            if (!peer.Reading || pending.IsCompleted || client.CanSend ||
                source.Token.IsCancellationRequested != (reply == Refusal))
                throw new Exception("Lost source ownership or failed to monitor the response");
            source.Release.SetResult();
            if (reply == Refusal)
            {
                if ((await pending).StatusCode != 413 || peer.Sent.EndsWith('*')) throw new Exception("Late write");
            }
            else
            {
                if (reply == "") await Reject<IOException>(pending);
                else if ((await pending).StatusCode != 200 || !peer.Sent.EndsWith("**")) throw new Exception("Lost write");
            }
            if (source.Closed || client.CanSend != (reply == Ok)) throw new Exception("Incorrect source retirement");
        }
    }

    static async Task CheckWindow()
    {
        int pass = 0;
        foreach (var chunked in new[] { false, true })
        foreach (int size in new[] { 0, 1, 2, 15, 16, 255, 256, 8179, 8180, 8181, 8192, 8193, 16385 })
        foreach (int width in new[] { 1, 13, 257, 16384 })
        foreach (bool expect in size == 0 ? new[] { false } : new[] { false, true })
        {
            byte[] data = Enumerable.Range(0, size).Select(i => (byte)i).ToArray();
            var peer = new Peer((expect ? Grant : "") + Ok);
            await using var client = new ClientConnection(peer, "example.org", new() { MaxRequestBodyBytes = size });
            var source = new Source(chunked ? data : [..data, 42], width);
            var reply = await client.SendAsync(Request(source, chunked ? null : size, expect));
            var expected = new StringBuilder(Start);
            if (expect) expected.Append("Expect: 100-continue\r\n");
            if (chunked)
            {
                expected.Append(Chunks);
                for (int i = 0; i < size;)
                {
                    int n = Math.Min(Math.Min(width, 8180), size - i);
                    expected.Append($"{n:x}\r\n").Append(Encoding.Latin1.GetString(data, i, n)).Append("\r\n");
                    i += n;
                }
                expected.Append("0\r\n\r\n");
            }
            else expected.Append($"Content-Length: {size}\r\n\r\n").Append(Encoding.Latin1.GetString(data));
            if (reply.StatusCode != 200 || !client.CanSend || source.Closed || source.Consumed != size ||
                peer.Sent != expected.ToString() || (!chunked && size == 0 && source.Reads != 0))
                throw new Exception($"Wrong upload at {size}, {width}, chunked {chunked}, expect {expect}");
            pass++;
        }
        Console.WriteLine($"{pass} exact upload wire images passed");
    }

    internal static async Task CheckProbe()
    {
        var peer = new Peer(Ok);
        await using var client = new ClientConnection(peer, "example.org", new() { MaxRequestBodyBytes = 2 });
        var source = new Source("abcd"u8.ToArray(), 4);
        await Reject<InvalidDataException>(client.SendAsync(Request(source, null)));
        if (client.CanSend || source.Closed || peer.Sent != Start + Chunks + "2\r\nab\r\n")
            throw new Exception("Wrong overflow output");
        Console.WriteLine($"Rejected after one chunk, retired, source consumed {source.Consumed}");
        if (source.Consumed != 3) throw new InvalidDataException("Oversized EOF probe");
    }

    static async Task CheckCancellation()
    {
        foreach (int? length in new int?[] { 2, null })
        {
            var peer = new Peer("");
            await using var client = new ClientConnection(peer, "example.org");
            using var cancel = new CancellationTokenSource();
            var source = new Pending(false);
            var pending = client.SendAsync(Request(source, length), cancel.Token);
            cancel.Cancel();
            if (!source.Token.IsCancellationRequested || pending.IsCompleted || client.CanSend)
                throw new Exception("Returned a borrowed source on cancellation");
            source.Release.SetResult();
            await Reject<OperationCanceledException>(pending);
            if (source.Closed || !peer.Sent.EndsWith("\r\n\r\n") || client.CanSend)
                throw new Exception("Released a cancelled upload incorrectly");
        }
    }

    static ClientRequest Trailing(Stream source, string[] names, Func<IReadOnlyList<HttpField>> read, int? length = null) =>
        new("POST", "/echo") { Upload = new(source, length) { Trailers = new(names, _ => new(read())) } };

    // RFC 9110 §§6.5.1 and 6.6.2. The exact bytes when a trailer is accepted. Otherwise
    // nothing after the last content chunk, so the server never sees a complete request.
    static async Task CheckTrailers()
    {
        string many = new('v', 8000);
        var x = new HttpField("X-Sum", "1");
        (string[] Names, HttpField[] Fields, string? Wire)[] cases =
        [
            (["X-Sum"], [x], "X-Sum: 1\r\n"),
            (["X-Sum", "Content-Digest"], [new("content-digest", "a=:YQ==:"), x], "content-digest: a=:YQ==:\r\nX-Sum: 1\r\n"),
            (["X-Sum"], [x, new("x-sum", "")], "X-Sum: 1\r\nx-sum: \r\n"),
            (["X-Sum"], [], ""),
            (["X-Sum"], [new("X-Other", "1")], null),
            (["X-Sum"], [x, new("Content-Length", "1")], null),
            (["X-Sum"], [new("X-Sum", "1\r\nX-Sum: 2")], null),
            (["X-Sum"], [new("X-Sum", "\u00e9")], null),
            (["X-Sum"], [new("X-Sum", null!)], null),
            (["X-Sum"], [.. Enumerable.Repeat(x, 100)], string.Concat(Enumerable.Repeat("X-Sum: 1\r\n", 100))),
            (["X-Sum"], [.. Enumerable.Repeat(x, 101)], null),
            (["X-Sum"], [.. Enumerable.Repeat(new HttpField("X-Sum", many), 9)], null),
        ];
        foreach (var (names, fields, wire) in cases)
        {
            var peer = new Peer(Ok);
            await using var client = new ClientConnection(peer, "example.org");
            var source = new Source("ab"u8.ToArray(), 8);
            int reads = 0;
            var request = Trailing(source, names, () => { if (source.Reads != 2) throw new Exception("Read early"); reads++; return fields; });
            string sent = Start + "Transfer-Encoding: chunked\r\nTrailer: " + string.Join(", ", names) + "\r\n\r\n2\r\nab\r\n";
            if (wire == null) await Reject<Exception>(client.SendAsync(request));
            else if ((await client.SendAsync(request)).StatusCode != 200) throw new Exception("Trailer reply");
            if (reads != 1 || client.CanSend != (wire != null) || peer.Sent != (wire == null ? sent : sent + "0\r\n" + wire + "\r\n"))
                throw new Exception($"Wrong trailer bytes: {peer.Sent}");
        }

        // Nothing is sent or read for a name we would not send, or without chunks.
        var idle = new Peer(Ok);
        await using var ready = new ClientConnection(idle, "example.org");
        var body = new Source("ab"u8.ToArray(), 8);
        string[][] refused = [[], ["Content-Length"], ["X-"], ["X Sum"], ["X-A", "x-a"], ["X-A, X-B"], [null!],
            [.. Enumerable.Range(0, 101).Select(i => $"X-{i}")], [.. Enumerable.Range(0, 5).Select(i => "X-" + i + many)]];
        foreach (var names in refused)
            await Reject<InvalidDataException>(ready.SendAsync(Trailing(body, names, () => [])));
        await Reject<InvalidDataException>(ready.SendAsync(Trailing(body, ["X-Sum"], () => [], 2)));
        var full = Trailing(body, ["X-Sum"], () => []);
        for (int i = 0; i < 98; i++) full.Headers.Add(new("X-H", "1"));
        await Reject<InvalidDataException>(ready.SendAsync(full));
        if (!ready.CanSend || idle.Sent != "" || body.Reads != 0) throw new Exception("Trailer preflight touched I/O");
        full.Headers.RemoveAt(0);
        if ((await ready.SendAsync(full)).StatusCode != 200) throw new Exception("Trailer field budget");

        // A source that fails and a refusal both end the upload before the trailers are read.
        foreach (bool refuse in new[] { false, true })
        {
            var peer = new Peer(refuse ? Refusal : "");
            await using var client = new ClientConnection(peer, "example.org");
            var source = new Pending(!refuse);
            var pending = client.SendAsync(Trailing(source, ["X-Sum"], () => throw new Exception("Read trailers")));
            source.Release.SetResult();
            if (!refuse) await Reject<IOException>(pending);
            else if ((await pending).StatusCode != 413) throw new Exception("Refusal");
            if (client.CanSend || !peer.Sent.EndsWith("Trailer: X-Sum\r\n\r\n")) throw new Exception("Sent a trailer after a failure");
        }

        // A refusal can also arrive while the trailers are being read.
        {
            var peer = new Peer(Refusal);
            await using var client = new ClientConnection(peer, "example.org");
            var hold = new TaskCompletionSource<IReadOnlyList<HttpField>>(TaskCreationOptions.RunContinuationsAsynchronously);
            var pending = client.SendAsync(new("POST", "/echo") { Upload = new(Stream.Null) { Trailers = new(["X-Sum"], _ => new(hold.Task)) } });
            if (pending.IsCompleted) throw new Exception("Returned before the trailers settled");
            hold.SetResult([x]);
            if ((await pending).StatusCode != 413 || client.CanSend || !peer.Sent.EndsWith("Trailer: X-Sum\r\n\r\n"))
                throw new Exception("Late trailer");
        }
        Console.WriteLine($"{cases.Length} trailer sections, {refused.Length + 2} refused before sending and 3 failures passed");
    }

    // A caller can keep each interim reply. Reading on must not change it.
    static async Task CheckInterim()
    {
        var kept = new List<ClientInterim>();
        var peer = new Peer("HTTP/1.1 103 Hints\r\nLink: a\r\n\r\nHTTP/1.1 103 Hints\r\nLink: b\r\n\r\n" + Ok);
        await using var client = new ClientConnection(peer, "example.org");
        var reply = await client.SendAsync(new("GET", "/") { OnInterim = (interim, _) => { kept.Add(interim); return default; } });
        if (kept is not [{ StatusCode: 103, Headers: [{ Value: "a" }] }, { StatusCode: 103, Headers: [{ Value: "b" }] }] ||
            reply.Headers is not [{ Value: "0" }]) throw new Exception("Interim fields changed");
        // Without a function the fields are dropped.
        kept.Clear();
        var second = new Peer("HTTP/1.1 103 Hints\r\nLink: a\r\n\r\n" + Ok);
        await using var plain = new ClientConnection(second, "example.org");
        if ((await plain.SendAsync(new("GET", "/"))).Headers is not [{ Value: "0" }] || kept.Count != 0) throw new Exception("Leaked a hint");
    }

    internal static async Task Check()
    {
        await CheckPreflight();
        await CheckInterim();
        await CheckTrailers();
        await CheckWindow();
        await CheckProbe();
        await CheckCancellation();
        await CheckRefusal();
        foreach (bool chunked in new[] { false, true })
        {
            var peer = new Peer(Ok);
            await using var client = new ClientConnection(peer, "example.org", new() { MaxRequestBodyBytes = 2 });
            var source = new Source(chunked ? "abc"u8.ToArray() : "a"u8.ToArray(), 2);
            if (chunked) await Reject<InvalidDataException>(client.SendAsync(Request(source, null)));
            else await Reject<EndOfStreamException>(client.SendAsync(Request(source, 2)));
            if (client.CanSend || source.Closed || peer.Sent != Start +
                (chunked ? Chunks + "2\r\nab\r\n" : "Content-Length: 2\r\n\r\na"))
                throw new Exception("Committed a failed upload");
        }
        Console.WriteLine("Upload preflight, refusal, ownership, underflow and overflow passed");
    }

    // Generate only the requested slice. The same source pattern runs in
    // all three clients, including the process memory experiment.
    sealed class Pattern(int size, int width) : Source([], 1)
    {
        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            token.ThrowIfCancellationRequested();
            if (buffer.IsEmpty) throw new Exception("Empty source read");
            int n = Math.Min(Math.Min(buffer.Length, width), size - Consumed);
            for (int i = 0; i < n; i++) buffer.Span[i] = (byte)(97 + Consumed + i);
            Consumed += n;
            return ValueTask.FromResult(n);
        }
    }

    internal static async Task Observe(string[] args)
    {
        int port = int.Parse(args[1]);
        int? length = args[2] == "-" ? null : int.Parse(args[2]);
        var options = new ClientOptions { MaxRequestBodyBytes = int.Parse(args[3]) };
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}", options);
        var source = new Pattern(int.Parse(args[4]), int.Parse(args[5]));
        var sink = new Peer("");
        int status;
        try { status = (await client.DownloadAsync(Request(source, length, args[6] == "1"), sink)).StatusCode; }
        catch (Exception e) when (e is IOException or InvalidDataException) { status = 0; }
        if (source.Closed) throw new Exception("Closed caller-owned input");
        Console.WriteLine($"{status} {source.Consumed} {(client.CanSend ? 1 : 0)} {sink.Sent.Length}");
    }

    // tests/library/interim.py. Print each interim reply as it arrives, and fail at the numbered one.
    internal static async Task Interim(string[] args)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", int.Parse(args[1]));
        await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{args[1]}");
        int left = int.Parse(args[3]);
        Func<ClientInterim, CancellationToken, ValueTask> Report(int index) => async (reply, _) =>
        {
            Console.WriteLine($"interim {index} {reply.StatusCode} {string.Join(';', reply.Headers.Select(f => f.Name + "=" + f.Value))}");
            await Task.Yield();
            if (--left == 0) throw new IOException("Told to fail");
        };
        ValueTask Final(ClientResponse reply, CancellationToken _ = default)
        {
            Console.WriteLine($"final {reply.StatusCode} {string.Join(';', reply.Headers.Select(f => f.Name + "=" + f.Value))}");
            return default;
        }
        try
        {
            if (args[2] == "pipeline")
                await client.PipelineAsync([new("HEAD", "/1") { OnInterim = Report(0) }, new("GET", "/2") { OnInterim = Report(1) }], Final);
            else
                await Final(await client.SendAsync(new(args[2] == "get" ? "GET" : "POST", "/1")
                {
                    OnInterim = Report(0),
                    ExpectContinue = args[2] == "expect",
                    Upload = args[2] == "get" ? null : new(new Source("ab"u8.ToArray(), 8)),
                }));
        }
        catch (Exception e) when (e is IOException or InvalidDataException) { }
        Console.WriteLine(client.CanSend ? "ready" : "closed");
    }

    // tests/library/upload_trailers.py. Fields are name=value, one to a line. "!" fails the callback.
    internal static async Task SendTrailers(string[] args)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", int.Parse(args[1]));
        await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{args[1]}");
        string[] names = args[2] == "" ? [] : args[2].Split(',');
        var request = Trailing(args[3] == "?" ? new Slow() : new Source("ab"u8.ToArray(), 8), names, () => args[3] is "!" or "?" ? throw new IOException() :
            [.. args[3].Split('\n', StringSplitOptions.RemoveEmptyEntries).Select(line => line.Split('=', 2)).Select(f => new HttpField(f[0], f[1]))]);
        var sink = new Peer("");
        int status;
        try { status = (await client.DownloadAsync(request, sink)).StatusCode; }
        catch (Exception e) when (e is IOException or InvalidDataException) { status = 0; }
        int next = client.CanSend ? (await client.SendAsync(new("GET", "/next"))).StatusCode : 0;
        Console.WriteLine($"{status} {next} {sink.Sent}");
    }

    internal static async Task Echo(int port)
    {
        using var socket = new TcpClient();
        await socket.ConnectAsync("127.0.0.1", port);
        await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}");
        var data = new byte[262171];
        new Random(42).NextBytes(data);
        foreach (int? length in new int?[] { data.Length, null })
        foreach (bool expect in new[] { false, true })
        {
            var source = new Source(data, 4093);
            var peer = new Peer("");
            var result = await client.DownloadAsync(Request(source, length, expect), peer);
            if (source.Closed || !client.CanSend || result.StatusCode != 200 || result.StreamedBytes != data.Length ||
                !peer.Matches(data)) throw new Exception("Echo mismatch");
        }
        var next = await client.SendAsync(new("GET", "/"));
        if (next.StatusCode != 200 || !next.Body.Span.SequenceEqual("Hello World!"u8)) throw new Exception("Successor");
        Console.WriteLine($"Four streamed uploads and downloads of {data.Length} bytes plus successor passed");
    }
}
