using Http11;

// The first write deliberately holds the transport's pooled memory.
// Cancellation is a request to stop, never permission to return that array.
static class DownloadChecks
{
    sealed class Peer(byte[] bytes, int width) : TestConnection(bytes, width)
    {
        internal int Reads, Writes;
        internal bool Closed;
        public override ValueTask<int> ReadAsync(Memory<byte> data, CancellationToken token = default)
        {
            Reads++;
            return base.ReadAsync(data, token);
        }
        public override ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
        {
            Writes++;
            return base.WriteAsync(data, token);
        }
        protected override void Dispose(bool disposing) => Closed = true;
    }

    sealed class Hold() : TestConnection([])
    {
        internal readonly TaskCompletionSource Started = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal bool Closed;

        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
        {
            if (!data.Span.SequenceEqual("a"u8)) throw new Exception("Unexpected first slice");
            Started.SetResult();
            await Release.Task;
            if (!data.Span.SequenceEqual("a"u8)) throw new Exception("Reused destination memory");
            token.ThrowIfCancellationRequested();
        }

        protected override void Dispose(bool disposing) => Closed = true;
    }

    static readonly ClientRequest Get = new("GET", "/");

    static async Task Reject<T>(ValueTask<ClientResponse> task) where T : Exception
    {
        try { await task; }
        catch (T) { return; }
        throw new Exception($"Expected {typeof(T).Name}");
    }

    internal static async Task Check()
    {
        var wire = "HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nab"u8.ToArray();
        var peer = new Peer(wire, wire.Length - 1);
        await using (var client = new ClientConnection(peer, "example.org"))
        {
            using var stop = new CancellationTokenSource();
            var sink = new Hold();
            var download = client.DownloadAsync(Get, sink, stop.Token);
            await sink.Started.Task.WaitAsync(TimeSpan.FromSeconds(10));
            await Reject<InvalidOperationException>(client.SendAsync(Get));
            stop.Cancel();
            if (client.CanSend || download.IsCompleted || peer.Reads != 1 || peer.Writes != 1)
                throw new Exception("No backpressure or released a pending destination");
            sink.Release.SetResult();
            await Reject<OperationCanceledException>(download);
            if (client.CanSend || sink.Closed || !peer.Closed || peer.Reads != 1)
                throw new Exception("Lost ownership during cancellation");
        }

        // One response per read. A subsequent request is legal only after
        // the first response, its trailers and all writes have completed.
        byte[] chunked = "HTTP/1.1 103 Hint\r\nX-Hint: no\r\n\r\nHTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nX-A: first\r\n\r\n2\r\nab\r\n0\r\nX-A: last\r\n\r\n"u8.ToArray();
        peer = new Peer([..chunked, ..wire], chunked.Length);
        await using (var client = new ClientConnection(peer, "example.org"))
        {
            try { await client.DownloadAsync(Get, peer); throw new Exception("Accepted transport as sink"); }
            catch (ArgumentException) { }
            if (!client.CanSend || peer.Writes != 0) throw new Exception("Local validation wrote bytes");
            var first = await client.DownloadAsync(Get, Stream.Null);
            if (!client.CanSend || first.StreamedBytes != 2 || !first.Body.IsEmpty ||
                first.Headers.Count != 2 || first.Headers[1].Value != "first" ||
                first.Trailers.Count != 1 || first.Trailers[0].Value != "last")
                throw new Exception("Mixed sections or lost metadata");
            var next = await client.SendAsync(Get);
            if (!next.Body.Span.SequenceEqual("ab"u8) || next.StreamedBytes != null || peer.Writes != 2)
                throw new Exception("Lost buffered successor");
        }

        foreach (byte[] response in new[] { wire, chunked })
        {
            peer = new Peer(response, response.Length);
            await using var client = new ClientConnection(peer, "example.org", new() { MaxResponseBodyBytes = 1 });
            var sink = new Peer([], 1);
            await Reject<InvalidDataException>(client.DownloadAsync(Get, sink));
            if (client.CanSend || sink.Writes != 0 || sink.Closed) throw new Exception("Late size check");
        }

        peer = new Peer("HTTP/1.1 413 Refused\r\nContent-Length: 2\r\n\r\nno"u8.ToArray(), 1);
        await using (var client = new ClientConnection(peer, "example.org"))
        {
            var post = new ClientRequest("POST", "/", "skip"u8.ToArray()) { ExpectContinue = true };
            var result = await client.DownloadAsync(post, Stream.Null);
            if (result.StatusCode != 413 || result.StreamedBytes != 2 || client.CanSend || peer.Writes != 1)
                throw new Exception("Incorrect early final delivery");
        }
        Console.WriteLine("Download cancellation, stalled destination, ownership, successor, limits and early final passed.");
    }
}
