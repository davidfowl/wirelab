using Http11;

sealed class ClientChecks(byte[] input, bool stall = false) : TestConnection(input)
{
    readonly TaskCompletionSource pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
    bool closed;

    protected override void Dispose(bool disposing)
    {
        closed = true;
        base.Dispose(disposing);
    }

    public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        if (stall)
        {
            pending.SetResult();
            await Task.Delay(Timeout.InfiniteTimeSpan, token);
        }
        return await base.ReadAsync(buffer, token);
    }

    static async Task Reject<T>(ValueTask<ClientResponse> operation) where T : Exception
    {
        try { await operation; }
        catch (T) { return; }
        throw new Exception($"Expected {typeof(T).Name}");
    }

    // Suspend every exchange before its first response byte. Each caller
    // must still own its result after other requests reuse async machinery.
    sealed class Delayed(byte[] input) : TestConnection(input)
    {
        readonly TaskCompletionSource release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public void Release() => release.SetResult();

        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            await release.Task.WaitAsync(token);
            return await base.ReadAsync(buffer, token);
        }
    }

    static async Task CheckIsolation()
    {
        List<(int Id, ClientResponse Response)> retained = [];
        for (int i = 0; i < 64; ++i)
        {
            var bytes = System.Text.Encoding.ASCII.GetBytes(
                $"HTTP/1.1 200 OK\r\nX-Id: {i}\r\nContent-Length: 1\r\n\r\n{(char)('A' + i % 26)}");
            var peer = new Delayed(bytes);
            await using var client = new ClientConnection(peer, "proxy.test");
            using var stop = new CancellationTokenSource();
            var request = new ClientRequest("GET", "/") { ForwardAuthority = $"origin-{i}.test" };
            var pending = client.SendAsync(request, stop.Token);
            if (pending.IsCompleted) throw new Exception("Expected a suspended read");
            if (i % 4 == 1)
            {
                stop.Cancel();
                await Reject<OperationCanceledException>(pending);
                if (client.CanSend) throw new Exception("Reused a cancelled exchange");
            }
            else
            {
                peer.Release();
                retained.Add((i, await pending));
                if (!client.CanSend) throw new Exception("Lost a completed exchange");
            }
        }
        foreach (var (id, response) in retained)
            if (response.Headers[0].Value != id.ToString() || response.Body.Length != 1 ||
                response.Body.Span[0] != 'A' + id % 26)
                throw new Exception("Retained response changed after another exchange");
    }

    public static async Task Check()
    {
        await CheckIsolation();
        var get = new ClientRequest("GET", "/");
        var input = "HTTP/1.1 200 OK\r\nContent-Length: 1\r\n\r\nx"u8.ToArray();
        var stream = new ClientChecks(input);
        await using (var client = new ClientConnection(stream, "example.org"))
        {
            foreach (var (name, value) in new[] { ("Host", "other"), ("Connection", "close"),
                ("Content-Length", "1"), ("Expect", "100-continue"), ("X-Value", "abc\r\n") })
            {
                var bad = new ClientRequest("GET", "/") { Headers = { new(name, value) } };
                await Reject<InvalidDataException>(client.SendAsync(bad));
                if (!client.CanSend || stream.output.WrittenCount != 0) throw new Exception("Validation wrote bytes");
            }
            using var cancelled = new CancellationTokenSource();
            cancelled.Cancel();
            await Reject<OperationCanceledException>(client.SendAsync(get, cancelled.Token));
            var result = await client.SendAsync(get);
            if (!client.CanSend || !result.Body.Span.SequenceEqual("x"u8)) throw new Exception("Valid retry failed");
        }
        if (!stream.closed) throw new Exception("Stream was not disposed");

        // Force an unsolicited suffix in the same read. A complete response
        // stays publishable, but those extra bytes can never answer a later GET.
        stream = new ClientChecks([.. input, .. input]);
        await using (var client = new ClientConnection(stream, "example.org"))
        {
            var first = await client.SendAsync(get);
            if (!stream.closed || client.CanSend || first.StatusCode != 200) throw new Exception("Unowned suffix");
            await Reject<InvalidOperationException>(client.SendAsync(get));
        }

        stream = new ClientChecks("HTTP/1.1 103 Hints\r\n\r\n"u8.ToArray());
        await using (var client = new ClientConnection(stream, "example.org", new() { MaxInterim = 0 }))
        {
            await Reject<InvalidDataException>(client.SendAsync(get));
            if (!stream.closed || client.CanSend) throw new Exception("Interim budget ignored");
        }

        var post = new ClientRequest("POST", "/", "body"u8.ToArray()) { ExpectContinue = true };
        stream = new ClientChecks(input);
        await using (var client = new ClientConnection(stream, "example.org", new() { MaxInterim = 0 }))
        {
            var result = await client.SendAsync(post);
            if (!stream.closed || client.CanSend || !stream.output.WrittenSpan.EndsWith("\r\n\r\n"u8)
                || !result.Body.Span.SequenceEqual("x"u8)) throw new Exception("Final lost at zero interim budget");
        }

        // The caller cancelling a waiting read cannot authorize an upload.
        stream = new ClientChecks([], stall: true);
        await using (var client = new ClientConnection(stream, "example.org",
            new() { ContinueTimeout = TimeSpan.FromSeconds(15) }))
        {
            using var cancel = new CancellationTokenSource();
            var waiting = client.SendAsync(post, cancel.Token);
            await stream.pending.Task.WaitAsync(TimeSpan.FromSeconds(5));
            cancel.Cancel();
            await Reject<OperationCanceledException>(waiting);
            if (!stream.closed || client.CanSend || !stream.output.WrittenSpan.EndsWith("\r\n\r\n"u8))
                throw new Exception("Cancellation while awaiting Continue released the body");
        }

        stream = new ClientChecks([], stall: true);
        await using (var client = new ClientConnection(stream, "example.org"))
        {
            using var cancel = new CancellationTokenSource();
            var reading = client.SendAsync(get, cancel.Token);
            await stream.pending.Task.WaitAsync(TimeSpan.FromSeconds(5));
            int sent = stream.output.WrittenCount;
            await Reject<InvalidOperationException>(client.SendAsync(get));
            cancel.Cancel();
            await Reject<OperationCanceledException>(reading);
            await Reject<InvalidOperationException>(client.SendAsync(get));
            if (!stream.closed || client.CanSend || sent == 0 || stream.output.WrittenCount != sent)
                throw new Exception("Unexpected write after cancellation");
        }
        Console.WriteLine("Client isolation, preflight, read-ahead, interim limit, cancellation and single-owner checks passed");
    }
}
