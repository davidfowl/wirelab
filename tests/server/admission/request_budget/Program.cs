using Http11;

// #453. One hosted transport and one application permit have different lifetimes.
var connections = new ConnectionBudget(1);
var requests = new RequestConcurrencyBudget(1);
var options = new ServerOptions { ConnectionBudget = connections, RequestConcurrency = requests };
using var watchdog = new CancellationTokenSource(TimeSpan.FromSeconds(10));
var deadline = watchdog.Token;
using var stop = new CancellationTokenSource();
var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
var finish = new TaskCompletionSource<HttpResponse>(TaskCreationOptions.RunContinuationsAsynchronously);

Console.WriteLine("""
    trace "request concurrency"
      from scenario 1 seed 0
      observes entered, cancelled, refused, returned, reused
      expect holds
    """);

void Mark(string name, int tick, int expected, int? status = null)
{
    int free = requests.Available;
    int slots = connections.Available;
    string first = name == "returned" ? "" : $"{status ?? slots},";
    Console.WriteLine($"  {name}({first}{free}) {tick}");
    if (free != expected)
        throw new InvalidDataException($"{name} expected {expected} free requests, got {free}");
    if (slots != (name == "entered" ? 0 : 1))
        throw new InvalidDataException($"{name} unexpected free connections {slots}");
}

using var peer = new TestConnection("GET / HTTP/1.1\r\nHost: example.test\r\n\r\n"u8.ToArray());
var serving = HttpServer.ServeConnectionAsync(peer, options, (_, _) =>
{
    entered.SetResult();
    return new(finish.Task); // Deliberately ignore cancellation.
}, stop.Token);
await entered.Task.WaitAsync(deadline);
Mark("entered", 1, 0);
stop.Cancel();
try { await serving.WaitAsync(deadline); throw new InvalidDataException("Cancellation ignored"); }
catch (OperationCanceledException) when (serving.IsCanceled) { }
Mark("cancelled", 2, 0);

var post = Endpoint.Buffered("POST", "/", HeaderProjection.None, (request, _) =>
{
    if (!request.Body.Span.SequenceEqual("x"u8) || requests.Available != 0)
        throw new InvalidDataException("Expected one admitted byte and a held permit");
    return new(new HttpResponse(204));
}, maxConcurrentRequests: 1);
var plan = new EndpointPlan(options, [post], maxConcurrentRequests: 1);
using var refused = new Upload();
await plan.ServeConnectionAsync(refused, deadline);
Mark("refused", 3, 0, refused.Status(503));

finish.SetException(new InvalidOperationException("Late handler failure"));
while (requests.Available == 0) await Task.Delay(1, deadline);
Mark("returned", 4, 1);

// The same route and plan must both have rolled back their local reservations.
using var retry = new Upload();
await plan.ServeConnectionAsync(retry, deadline);
Mark("reused", 5, 1, retry.Status(204));

sealed class Upload() : TestConnection(
    "POST / HTTP/1.1\r\nHost: example.test\r\nExpect: 100-continue\r\nContent-Length: 1\r\nConnection: close\r\n\r\n"u8.ToArray())
{
    static ReadOnlySpan<byte> Continue => "HTTP/1.1 100 Continue\r\n\r\n"u8;
    bool sent;

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        int count = Read(buffer.Span);
        if (count != 0 || buffer.IsEmpty || sent) return new(count);
        if (!output.WrittenSpan.SequenceEqual(Continue))
            throw new InvalidDataException("Server asked for the body before Continue");
        sent = true;
        buffer.Span[0] = (byte)'x';
        return new(1);
    }

    public int Status(int expected)
    {
        var reply = output.WrittenSpan;
        if (sent != (expected == 204)) throw new InvalidDataException("Unexpected upload grant");
        if (sent) reply = reply[Continue.Length..];
        if (!reply.StartsWith("HTTP/1.1 "u8) || reply.IndexOf("\r\n\r\n"u8) != reply.Length - 4)
            throw new InvalidDataException("Expected exactly one complete final head");
        int status = int.Parse(reply[9..12]);
        if (status != expected) throw new InvalidDataException($"Expected {expected}, got {status}");
        return status;
    }
}
