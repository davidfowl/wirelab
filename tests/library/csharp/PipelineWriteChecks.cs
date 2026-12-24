using Http11;

static class PipelineWriteChecks
{
    static readonly ClientRequest[] Batch = [new("HEAD", "/1"), new("GET", "/2")];

    sealed class Peer(byte[] input, int width, int cut) : TestConnection(input)
    {
        public int Fetched, Flushes, Disposed;
        public ReadOnlySpan<byte> Sent => output.WrittenSpan;
        public bool PauseWrite, PauseFlush, CompleteLate;
        public readonly TaskCompletionSource Paused = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Resume = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            if (PauseWrite || PauseFlush) throw new Exception("Read after cancellation");
            int n = Read(buffer.Span);
            Fetched += n;
            return new(n);
        }

        async Task Pause(CancellationToken token)
        {
            Paused.SetResult();
            await Resume.Task.WaitAsync(CompleteLate ? CancellationToken.None : token);
        }

        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> data, CancellationToken token = default)
        {
            // Stream.WriteAsync reports success for the entire memory or throws.
            // Simulate progress and a terminal failure inside that operation.
            while (!data.IsEmpty)
            {
                int n = Math.Min(Math.Min(width, data.Length), cut - Sent.Length);
                if (n == 0) throw new IOException("Scripted stop");
                await base.WriteAsync(data[..n], token);
                data = data[n..];
                if (PauseWrite) await Pause(token);
            }
        }

        public override Task FlushAsync(CancellationToken token)
        {
            Flushes++;
            return PauseFlush ? Pause(token) : Task.CompletedTask;
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) Disposed++;
            base.Dispose(disposing);
        }
    }

    static async Task Cancel(bool flush, bool late)
    {
        var peer = new Peer([], int.MaxValue, int.MaxValue)
            { PauseWrite = !flush, PauseFlush = flush, CompleteLate = late };
        await using var client = new ClientConnection(peer, "test");
        using var stop = new CancellationTokenSource();
        var running = client.PipelineAsync(Batch, (_, _) => throw new Exception("Published a reply"), stop.Token).AsTask();
        var guard = TimeSpan.FromSeconds(5);
        await peer.Paused.Task.WaitAsync(guard);
        if (running.IsCompleted || client.CanSend || peer.Sent.IsEmpty) throw new Exception("Expected pending send");
        stop.Cancel();
        if (late) peer.Resume.SetResult();
        try
        {
            await running.WaitAsync(guard);
            throw new Exception("Cancellation ignored");
        }
        catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
        if (client.CanSend || peer.Disposed != 1 || peer.Flushes != (flush ? 1 : 0))
            throw new Exception("Cancelled pipeline continued or retained the transport");
    }

    public static async Task Observe()
    {
        foreach (bool flush in new[] { false, true })
            foreach (bool late in new[] { false, true }) await Cancel(flush, late);

        while (Console.ReadLine() is string row)
        {
            var fields = row.Split(' ');
            int cut = fields[1] == "-" ? int.MaxValue : int.Parse(fields[1]);
            var peer = new Peer(Convert.FromHexString(fields[2]), int.Parse(fields[0]), cut);
            await using var client = new ClientConnection(peer, "test");
            int count = 0;
            bool ok = false;
            try
            {
                await client.PipelineAsync(Batch, (_, _) => { count++; return default; },
                    new CancellationToken(canceled: true));
                throw new Exception("Started a cancelled batch");
            }
            catch (OperationCanceledException) when (client.CanSend && peer.Sent.IsEmpty && peer.Flushes == 0) { }
            try
            {
                await client.PipelineAsync(Batch, (_, _) => { count++; return default; });
                ok = true;
            }
            catch (IOException) { }
            if (!client.CanSend)
            {
                if (peer.Disposed != 1 || peer.Flushes != 0) throw new Exception("Incomplete retirement");
                try
                {
                    await client.SendAsync(new("GET", "/next"));
                    throw new Exception("Accepted successor");
                }
                catch (InvalidOperationException) { }
            }
            var bytes = peer.Sent.IsEmpty ? "-" : Convert.ToHexStringLower(peer.Sent);
            Console.WriteLine($"{(ok ? 1 : 0)} {(client.CanSend ? 1 : 0)} {count} {peer.Fetched} {bytes}");
        }
    }
}
