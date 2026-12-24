using Http11;

// The transport owns a borrowed slice until its awaitable completes. Hold a
// write pending across cancellation and check the bytes before releasing it.
sealed class WriteLifetime(byte[] request, int pauseAt) : TestConnection(request)
{
    readonly TaskCompletionSource pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly TaskCompletionSource release = new(TaskCreationOptions.RunContinuationsAsynchronously);
    int writes;

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        if (++writes != pauseAt) return;
        byte[] snapshot = buffer.ToArray();
        pending.SetResult();
        await release.Task;
        if (!buffer.Span.SequenceEqual(snapshot))
            throw new InvalidDataException("Transport memory changed while WriteAsync was pending");
        token.ThrowIfCancellationRequested();
        throw new IOException("Simulated write failure");
    }

    public static async Task Check()
    {
        foreach (bool cancel in new[] { false, true })
        foreach (var (size, chunks, position, generated) in new[] {
            (3, false, 1, false), (65536, false, 2, false),
            (3, true, 1, false), (3, true, 2, false), (3, true, 3, false),
            (65536, false, 1, true), (3, true, 1, true), (3, true, 2, true) })
        {
            using var stop = new CancellationTokenSource();
            using var stream = new WriteLifetime(
                "GET / HTTP/1.1\r\nHost: example.org\r\nConnection: close, TE\r\nTE: trailers\r\n\r\n"u8.ToArray(),
                position);
            var response = generated
                ? HttpResponse.Write(size, static bytes => { bytes.Fill(42); return bytes.Length; })
                : new HttpResponse(200, new byte[size]);
            if (chunks) response.Trailers.Add(new("X-End", "yes"));
            var run = HttpServer.ServeConnectionAsync(stream, new ServerOptions(),
                (_, _) => ValueTask.FromResult(response), stop.Token);
            await stream.pending.Task.WaitAsync(TimeSpan.FromSeconds(5));
            if (cancel) stop.Cancel();
            if (run.IsCompleted) throw new InvalidDataException("Returned before transport completion");
            stream.release.SetResult();
            try
            {
                await run.WaitAsync(TimeSpan.FromSeconds(5));
                throw new InvalidDataException("Suppressed a failed write");
            }
            catch (OperationCanceledException) when (cancel) { }
            catch (IOException ex) when (!cancel && ex.Message == "Simulated write failure") { }
            if (stream.writes != position) throw new InvalidDataException("Wrote after commitment failed");
        }
        Console.WriteLine("16 pending write failures and cancellations passed");
    }
}
