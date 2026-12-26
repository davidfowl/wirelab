using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using Http11;

foreach (string mode in new[] { "immediate", "held", "stop", "slots" })
    foreach (int length in mode is "stop" or "slots" ? new[] { 1 } : new[] { 1, 16, 99 })
        for (int trial = 1; trial <= 3; trial++)
            await Run(mode, length, trial);

static async Task Run(string mode, int length, int trial)
{
    var events = new List<Stamp>();
    int active = 0, peak = 0;
    void Record(string kind, string id = "")
    {
        lock (events)
        {
            events.Add(new(kind, id, Stopwatch.GetTimestamp(), Environment.CurrentManagedThreadId));
            if (kind == "enter") peak = Math.Max(peak, ++active);
            if (kind == "exit") active--;
        }
    }

    using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(10));
    var token = deadline.Token;
    using var stop = CancellationTokenSource.CreateLinkedTokenSource(token);
    var ready = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    bool graceful = mode is "stop" or "slots";
    // With a complete pool B can already be accepted when A1 cancels.
    // Give the in-handler stop one slot, and the two-handler stop two.
    int capacity = mode == "stop" ? 1 : 2;
    int entered = 0;

    async ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken cancellation)
    {
        string id = request.Headers.Single(h => h.Name.Equals("X-Request", StringComparison.OrdinalIgnoreCase)).Value;
        Record("enter", id);
        try
        {
            if (request.Method != "GET" || request.Target != "/" + id[0])
                throw new InvalidDataException($"unexpected request {request.Target} for {id}");
            // Either callback can enter first. Keep B in its own slot
            // until A1 has started, even when the scheduler runs B first.
            if (mode == "held" && id == "b1") await ready.Task.WaitAsync(cancellation);
            if (graceful || (mode == "held" && id == "a1"))
            {
                // In the stop trial, cancel from A1 before yielding to
                // the slot loop. In the slots trial keep A1 and B1 pending.
                if (Interlocked.Increment(ref entered) == (mode == "slots" ? 2 : 1))
                {
                    if (mode == "stop")
                    {
                        Record("stop");
                        stop.Cancel();
                    }
                    ready.SetResult();
                }
                await release.Task.WaitAsync(cancellation);
            }
            return new HttpResponse(204) { Headers = { new("X-Request", id) } };
        }
        finally { Record("exit", id); }
    }

    using var listener = new TcpListener(IPAddress.Loopback, 0);
    listener.Start();
    var endpoint = (IPEndPoint)listener.LocalEndpoint;
    static byte[] Pipeline(string peer, int count)
    {
        var text = new StringBuilder();
        for (int i = 1; i <= count; i++)
        {
            text.Append($"GET /{peer} HTTP/1.1\r\nHost: local.test\r\nX-Request: {peer}{i}\r\n");
            if (i == count) text.Append("Connection: close\r\n");
            text.Append("\r\n");
        }
        return Encoding.ASCII.GetBytes(text.ToString());
    }

    async Task Queue(TcpClient client, string peer, int count)
    {
        byte[] data = Pipeline(peer, count);
        Record("connect", peer);
        await client.ConnectAsync(endpoint, token);
        Record("connected", peer);
        Record("send", peer);
        await client.GetStream().WriteAsync(data, token);
        Record("sent", peer);
    }

    async Task Replies(TcpClient client, string peer, int count)
    {
        using var reader = new StreamReader(client.GetStream(), Encoding.ASCII, false, leaveOpen: true);
        Record("read", peer);
        for (int i = 1; i <= count; i++)
        {
            string? status = await reader.ReadLineAsync(token);
            if (status is null || !status.StartsWith("HTTP/1.1 204 ", StringComparison.Ordinal))
                throw new InvalidDataException($"{peer}{i}: expected 204, got {status}");
            string? id = null;
            while (true)
            {
                string line = await reader.ReadLineAsync(token) ?? throw new EndOfStreamException();
                if (line.Length == 0) break;
                if (!line.StartsWith("X-Request:", StringComparison.OrdinalIgnoreCase)) continue;
                if (id != null) throw new InvalidDataException("duplicate response id");
                id = line["X-Request:".Length..].Trim();
            }
            if (id != peer + i) throw new InvalidDataException($"expected {peer}{i}, got {id}");
            Record("reply", id);
        }
        if (await reader.ReadLineAsync(token) != null) throw new InvalidDataException("unexpected response bytes");
        Record("eof", peer);
        client.Client.Shutdown(SocketShutdown.Send);
    }

    using var a = new TcpClient();
    using var b = new TcpClient();
    using var c = new TcpClient();
    try
    {
        await Queue(a, "a", length);
        await Queue(b, "b", 1);
        if (mode == "slots") await Queue(c, "c", 1);
        // Arm reads first. A synchronous listener call cannot defer the
        // clients' first attempt to read until after all callbacks return.
        Task readA = Replies(a, "a", length);
        Task readB = mode == "stop" ? Task.CompletedTask : Replies(b, "b", 1);
        var options = new ServerOptions { MaxConnections = capacity };
        Record("call");
        Task server = graceful
            ? HttpServer.ListenGracefullyAsync(listener.Server, options, Handle, stop.Token)
            : HttpServer.ListenAsync(listener.Server, options, Handle, stop.Token);
        Record("return");

        if (mode != "immediate")
        {
            await ready.Task.WaitAsync(token);
            if (mode == "held") await readB;
            if (mode == "slots")
            {
                // Both workers are holding requests. Leave C for the next owner.
                Record("stop");
                stop.Cancel();
            }
            Record("release");
            release.SetResult();
        }
        await Task.WhenAll(readA, readB);
        if (graceful)
        {
            var result = await ((Task<ShutdownResult>)server).WaitAsync(token);
            if (result != ShutdownResult.Drained) throw new InvalidDataException("failed to drain");
            Record("stopped");
            if (peak > 2) throw new InvalidDataException($"too many active handlers: {peak}");
            // The next owner can accept the unserved peer with the entire
            // original request still waiting on the borrowed listener.
            using var next = await listener.AcceptTcpClientAsync(token);
            byte[] expected = Pipeline(mode == "stop" ? "b" : "c", 1);
            byte[] actual = new byte[expected.Length];
            await next.GetStream().ReadExactlyAsync(actual, token);
            if (!actual.AsSpan().SequenceEqual(expected)) throw new InvalidDataException("wrong queued peer");
            Record("backlog");
        }
        else
        {
            Record("stop");
            stop.Cancel();
            try { await server.WaitAsync(token); }
            catch (OperationCanceledException) when (server.IsCanceled && !token.IsCancellationRequested) { }
            if (!server.IsCanceled) throw new InvalidDataException("expected cancellation");
            Record("stopped");
        }
        var ids = Enumerable.Range(1, length).Select(i => "a" + i).ToArray();
        string[] calls = events.Where(e => e.kind == "enter").Select(e => e.id).ToArray();
        if (!calls.Where(id => id.StartsWith('a')).SequenceEqual(ids) ||
            calls.Count(id => id == "b1") != (mode == "stop" ? 0 : 1) ||
            calls.Length != length + (mode == "stop" ? 0 : 1) ||
            active != 0 || peak > 2 || (mode == "slots" && peak != 2))
            throw new InvalidDataException("unexpected callback order or concurrency");
    }
    finally
    {
        release.TrySetResult();
        stop.Cancel();
        lock (events)
            Console.WriteLine(JsonSerializer.Serialize(new { mode, length, trial, capacity, frequency = Stopwatch.Frequency, peak, events }));
    }
}

record Stamp(string kind, string id, long tick, int thread);
