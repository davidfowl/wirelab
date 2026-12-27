using System.Text;
using Http11;

// Hold the caller's memory beyond cancellation. A complete response cannot
// release that memory or permit another send until the writer has settled.
// A short body shares its write with the head. A long one follows it.
sealed class ClientUploadChecks(byte[] response, int width, bool failWrite, byte[] body, bool joined) : TestConnection(response, width)
{
    readonly TaskCompletionSource release = new(TaskCreationOptions.RunContinuationsAsynchronously);
    int writes;
    bool cancelled, returned;

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        if (++writes == 1 && !joined)
        {
            await base.WriteAsync(buffer, token);
            return;
        }
        using var registration = token.Register(() => cancelled = true);
        await release.Task;
        var sent = joined ? buffer.Span[^body.Length..] : buffer.Span;
        if (!sent.SequenceEqual(body) || joined && !buffer.Span[..^body.Length].EndsWith("\r\n\r\n"u8)) throw new Exception("Upload changed");
        returned = true;
        token.ThrowIfCancellationRequested();
        if (failWrite) throw new IOException("Partial send");
    }

    public static async Task Check()
    {
        foreach (var status in new[] { 200, 399, 400, 413, 500, 599 })
        foreach (var width in new[] { 1, 8192 })
        foreach (var failWrite in new[] { false, true })
        foreach (var joined in new[] { false, true })
        {
            var head = $"HTTP/1.1 103 Hints\r\n\r\nHTTP/1.1 {status} Final\r\nContent-Length: 1\r\n\r\nx";
            var body = new byte[joined ? 3 : 8192];
            body.AsSpan().Fill((byte)'a');
            var stream = new ClientUploadChecks(Encoding.ASCII.GetBytes(head), width, failWrite, body, joined);
            await using var client = new ClientConnection(stream, "example.org");
            var request = new ClientRequest("POST", "/", body);
            var sending = client.SendAsync(request);
            bool refuse = status / 100 is 4 or 5;
            // The transport serves all reads inline. Only the write is suspended.
            if (sending.IsCompleted || client.CanSend || stream.cancelled != refuse)
                throw new Exception($"Wrong pending state for {status}");
            stream.release.SetResult();
            try
            {
                var reply = await sending;
                if ((!refuse && failWrite) || reply.StatusCode != status || !reply.Body.Span.SequenceEqual("x"u8))
                    throw new Exception($"Wrong publication for {status}");
            }
            catch (IOException) when (!refuse && failWrite) { }
            if (!stream.returned || stream.writes != (joined ? 1 : 2) || client.CanSend != (!refuse && !failWrite))
                throw new Exception($"Wrong terminal state for {status}");
        }
        Console.WriteLine("48 client upload schedules passed with a delayed write and inline reads");
    }
}
