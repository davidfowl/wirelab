using Http11;
using System.Text;

// Extend EndpointChecks.Specialized's absolute-form authority example to
// fixed borrowed requests. Serve a successor with a different authority.
sealed class Authority(byte[] data, int width) : TestConnection(data, width)
{
    static async Task Main()
    {
        const string first = "POST http://b.test/host HTTP/1.1\r\nHost: a.test\r\nContent-Length: 3\r\n\r\nabc";
        const string next = "POST /host HTTP/1.1\r\nHost: a.test\r\nContent-Length: 3\r\n\r\ndef";
        byte[] requests = Encoding.ASCII.GetBytes(first + next);
        foreach (int width in new[] { 1, first.Length - 2, 8192 })
        {
            int calls = 0;
            var budget = new RequestBodyBudget(3);
            var plan = new EndpointPlan(new() { BodyBudget = budget, MaxBodyBytes = 3, MaxRequests = 2 }, [
                Endpoint.Borrowed("POST", "/host", EndpointField.Required("Host"), request =>
                {
                    string expected = calls == 0 ? "b.test" : "a.test";
                    if (budget.Available != 0 || request.Authority != expected || request.SingleValue != expected ||
                        !request.Body.SequenceEqual(calls == 0 ? "abc"u8 : "def"u8))
                        throw new InvalidDataException("Request or authority mismatch");
                    calls++;
                    return request.Echo();
                })
            ]);
            using var peer = new Authority(requests, width);
            await plan.ServeConnectionAsync(peer);
            string replies = Encoding.ASCII.GetString(peer.output.WrittenSpan);
            if (calls != 2 || budget.Available != 3 || !replies.StartsWith("HTTP/1.1 200 OK\r\n", StringComparison.Ordinal) ||
                !replies.Contains("\r\n\r\nabcHTTP/1.1 200 OK\r\n", StringComparison.Ordinal) ||
                !replies.EndsWith("\r\n\r\ndef", StringComparison.Ordinal))
                throw new InvalidDataException("Response or refund mismatch");
        }
        Console.WriteLine("Borrowed authority, successor and budget passed at three read widths.");
    }
}
