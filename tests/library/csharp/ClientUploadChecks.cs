using System.Text;
using Http11;

// Hold the caller's memory beyond cancellation. A complete response cannot
// release that memory or permit another send until the writer has settled.
sealed class ClientUploadChecks(byte[] response, int width, bool failWrite) : TestConnection(response, width)
{
    readonly TaskCompletionSource release = new(TaskCreationOptions.RunContinuationsAsynchronously);
    int writes;
    bool cancelled, returned;

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        if (++writes == 1)
        {
            await base.WriteAsync(buffer, token);
            return;
        }
        using var registration = token.Register(() => cancelled = true);
        await release.Task;
        if (!buffer.Span.SequenceEqual("abc"u8)) throw new Exception("Upload changed");
        returned = true;
        token.ThrowIfCancellationRequested();
        if (failWrite) throw new IOException("Partial send");
    }

    public static async Task Check()
    {
        foreach (var status in new[] { 200, 399, 400, 413, 500, 599 })
        foreach (var width in new[] { 1, 8192 })
        foreach (var failWrite in new[] { false, true })
        {
            var head = $"HTTP/1.1 103 Hints\r\n\r\nHTTP/1.1 {status} Final\r\nContent-Length: 1\r\n\r\nx";
            var stream = new ClientUploadChecks(Encoding.ASCII.GetBytes(head), width, failWrite);
            await using var client = new ClientConnection(stream, "example.org");
            var request = new ClientRequest("POST", "/", "abc"u8.ToArray());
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
            if (!stream.returned || stream.writes != 2 || client.CanSend != (!refuse && !failWrite))
                throw new Exception($"Wrong terminal state for {status}");
        }
        Console.WriteLine("24 client upload schedules passed with a delayed write and inline reads");
    }
}
