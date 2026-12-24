#nullable enable
using System.Net;
using System.Net.Sockets;
using System.Text;
using Http11;

sealed class RequestBodyChecks(byte[] bytes, int width) : TestConnection(bytes, width)
{
    const string Post = "POST / HTTP/1.1\r\nHost: test\r\n";
    const string Chunked = Post + "Transfer-Encoding: chunked\r\n\r\n";
    const string Fixed = Post + "Content-Length: 3\r\n\r\n";
    const string Chunks = "1;x=y\r\na\r\n2\r\nbc\r\n0\r\nX-End: yes\r\n\r\n";
    const string Next = "GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";

    static void Require(bool ok)
    {
        if (!ok) throw new InvalidOperationException("Unexpected request body state");
    }

    string Output => Encoding.ASCII.GetString(output.WrittenSpan);

    static async Task CheckPair(bool chunked, int width, int take, bool drain)
    {
        string input = (chunked ? Chunked + Chunks : Fixed + "abc") + Next;
        var peer = new RequestBodyChecks(Encoding.ASCII.GetBytes(input), width);
        int calls = 0;
        bool complete = drain || (!chunked && take == 3);
        HttpRequestBody? retained = null;
        await HttpServer.ServeConnectionAsync(peer, new(), async (request, body, token) =>
        {
            calls++;
            Require(request.Body.IsEmpty && request.Trailers.Count == 0 && request.Authority == "test");
            if (calls == 2)
            {
                Require(request.Path == "/next" && body.IsComplete && body.ContentLength == 0);
                return new HttpResponse(204);
            }
            retained = body;
            Require(calls == 1 && !body.IsComplete && body.ContentLength == (chunked ? null : 3));
            var buffer = new byte[4];
            int n = 0;
            while (n < take)
            {
                int read = await body.ReadAsync(buffer.AsMemory(n, take - n));
                Require(read > 0);
                n += read;
            }
            Require(buffer.AsSpan(0, n).SequenceEqual("abc"u8[..n]) && buffer[n] == 0);
            if (drain) await body.DrainAsync();
            Require(body.IsComplete == complete);
            if (complete)
            {
                Require(await body.ReadAsync(buffer) == 0);
                Require(body.Trailers.Count == (chunked ? 1 : 0));
                if (chunked) Require(body.Trailers[0] == new HttpField("x-end", "yes"));
            }
            else
            {
                try { _ = body.Trailers; }
                catch (InvalidOperationException) { return new HttpResponse(200); }
                throw new Exception("Trailers published too early");
            }
            return new HttpResponse(200);
        });
        string[] messages = peer.Output.Split("\r\n\r\n");
        Require(calls == (complete ? 2 : 1) && messages.Length == calls + 1 && messages[^1] == "");
        Require(messages[0].StartsWith("HTTP/1.1 200 ") && messages[0].Contains("Connection: close") == !complete);
        if (complete) Require(messages[1].StartsWith("HTTP/1.1 204 ") && messages[1].Contains("Connection: close"));
        try { await retained!.ReadAsync(new byte[1]); }
        catch (ObjectDisposedException) { return; }
        throw new Exception("Escaped request reader still usable");
    }

    static async Task Error(string input, int status, int callsExpected)
    {
        var peer = new RequestBodyChecks(Encoding.ASCII.GetBytes(input), 1);
        int calls = 0;
        await HttpServer.ServeConnectionAsync(peer, new() { MaxBodyBytes = 3 }, async (_, body, _) =>
        {
            calls++;
            try { await body.DrainAsync(); }
            catch (IOException) { } // Swallowing the read failure must not turn it into HTTP success.
            return new HttpResponse(200);
        });
        Require(calls == callsExpected && peer.Output.StartsWith($"HTTP/1.1 {status} ") &&
            peer.Output.Contains("Connection: close") && peer.Output.Split("HTTP/1.1 ").Length == 2);
    }

    sealed class Pending() : TestConnection(Encoding.ASCII.GetBytes(Fixed))
    {
        internal readonly TaskCompletionSource Cancelled = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public override async ValueTask<int> ReadAsync(Memory<byte> bytes, CancellationToken token = default)
        {
            int n = Read(bytes.Span);
            if (n != 0) return n;
            using var registration = token.Register(() => Cancelled.TrySetResult());
            await Release.Task;
            token.ThrowIfCancellationRequested();
            return 0;
        }
    }

    static async Task Abandoned()
    {
        var peer = new Pending();
        Task<int>? read = null;
        bool rejected = false;
        var serving = HttpServer.ServeConnectionAsync(peer, new(), async (_, body, _) =>
        {
            read = body.ReadAsync(new byte[1]).AsTask();
            try { await body.DrainAsync(); }
            catch (InvalidOperationException) { rejected = true; }
            return new HttpResponse(200);
        });
        await peer.Cancelled.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Require(rejected && !serving.IsCompleted && !read!.IsCompleted);
        peer.Release.SetResult();
        try { await serving; }
        catch (OperationCanceledException)
        {
            try { await read!; }
            catch (OperationCanceledException) { return; }
        }
        throw new Exception("Unjoined request operation");
    }

    public static async Task Check()
    {
        int pairs = 0, cuts = 0;
        foreach (bool chunked in new[] { false, true })
        {
            string head = chunked ? Chunked : Fixed;
            string content = chunked ? Chunks : "abc";
            for (int width = 1; width <= head.Length + content.Length + Next.Length; width++)
            for (int take = 0; take <= 3; take++)
            foreach (bool drain in new[] { false, true })
            {
                await CheckPair(chunked, width, take, drain);
                pairs++;
            }
            for (int cut = 0; cut < content.Length; cut++)
            {
                await Error(head + content[..cut], 400, 1);
                cuts++;
            }
        }
        await Error(Chunked + "0\r\nContent-Length: 1\r\n\r\n" + Next, 400, 1);
        await Error(Chunked + "1\r\na\r\n3\r\nbcd\r\n0\r\n\r\n" + Next, 413, 1);
        await Error(Post + "Content-Length: 4\r\nExpect: 100-continue\r\n\r\n", 413, 0);
        await Abandoned();
        Console.WriteLine($"Request reader passed {pairs} prefix and drain schedules, {cuts} body cuts, limits and lifetime checks");
    }

    // A tiny adapter for other implementations to match. Publish application
    // observations separately so the peer can withhold content until demand.
    public static async Task Serve(string action)
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        Console.WriteLine(((IPEndPoint)listener.LocalEndpoint).Port);
        using var socket = await listener.AcceptTcpClientAsync();
        await HttpServer.ServeConnectionAsync(socket.GetStream(), new(), async (request, body, token) =>
        {
            if (request.Path == "/next")
            {
                Console.WriteLine("next");
                return new HttpResponse(204);
            }
            Console.WriteLine("head");
            byte[] first = new byte[1];
            if (await body.ReadAsync(first) != 1 || first[0] != 97) throw new InvalidDataException();
            Console.WriteLine("first");
            if (action == "drain") await body.DrainAsync();
            if (action == "read")
            {
                var rest = new byte[5];
                int at = 0;
                int n;
                while ((n = await body.ReadAsync(rest.AsMemory(at))) != 0) at += n;
                if (!rest.AsSpan(0, at).SequenceEqual("bc"u8)) throw new InvalidDataException();
            }
            Console.WriteLine(body.IsComplete ? $"complete {body.Trailers.Count}" : "partial");
            return new HttpResponse(200);
        });
        socket.Client.Shutdown(SocketShutdown.Send);
    }
}
