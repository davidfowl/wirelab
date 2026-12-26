using Http11;
using System.Text;

sealed class Hold(byte[] input, byte[] expected, int headLength, bool borrow) : TestConnection(input)
{
    readonly TaskCompletionSource writing = new(TaskCreationOptions.RunContinuationsAsynchronously);
    readonly TaskCompletionSource resume = new(TaskCreationOptions.RunContinuationsAsynchronously);
    ReadOnlyMemory<byte> firstBody;
    int reads;

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        if (reads++ == 0) firstBody = buffer.Slice(headLength, expected.Length);
        return base.ReadAsync(buffer, token);
    }

    public override async ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        if (buffer.Length == expected.Length)
        {
            if (buffer.Equals(firstBody) != borrow) throw new InvalidDataException("Unexpected body ownership");
            firstBody = default;
            writing.SetResult();
            // Model a transport that keeps using the slice after cancellation.
            await resume.Task;
            if (!buffer.Span.SequenceEqual(expected)) throw new InvalidDataException("Echo changed");
        }
        await base.WriteAsync(buffer, token);
    }

    static async Task Main(string[] args)
    {
        if (args is not ["before" or "borrow" or "direct"]) throw new ArgumentException("Expected build");
        const string head = "POST / HTTP/1.1\r\nHost: a\r\nContent-Length: ";
        string body = new('z', 8140);
        string prefix = head + body.Length + "\r\n\r\n";
        var input = Encoding.ASCII.GetBytes(prefix + body + head + "1\r\n\r\ny");
        foreach (bool cancel in new[] { false, true })
        {
            var budget = new RequestBodyBudget(body.Length);
            int calls = 0;
            using var peer = new Hold(input, Encoding.ASCII.GetBytes(body), prefix.Length, args[0] != "before");
            var plan = new EndpointPlan(new() { BodyBudget = budget, MaxBodyBytes = body.Length, MaxRequests = 2 }, [
                Endpoint.Borrowed("POST", "/", EndpointField.None, req =>
                {
                    if (!req.Body.SequenceEqual(calls++ == 0 ? peer.ExpectedBody : "y"u8))
                        throw new InvalidDataException("Request body");
                    return req.Echo();
                })
            ]);
            using var stop = new CancellationTokenSource();
            var pending = plan.ServeConnectionAsync(peer, stop.Token);
            await peer.writing.Task.WaitAsync(TimeSpan.FromSeconds(5));
            if (cancel) stop.Cancel();
            if (pending.IsCompleted || calls != 1 || peer.reads != 1 || budget.Available != 0)
                throw new InvalidDataException("Released or refilled before the write completed");
            peer.resume.SetResult();
            try { await pending.WaitAsync(TimeSpan.FromSeconds(5)); }
            catch (OperationCanceledException) when (cancel) { }
            if (budget.Available != body.Length || calls != (cancel ? 1 : 2) ||
                (!cancel && !peer.output.WrittenSpan.EndsWith("\r\n\r\ny"u8)))
                throw new InvalidDataException("Budget or successor");
        }
        Console.WriteLine("Held fixed echo and cancellation passed.");
    }

    ReadOnlySpan<byte> ExpectedBody => expected;
}
