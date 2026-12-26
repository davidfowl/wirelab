using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using Http11;

if (args.Length is < 1 or > 2 || !int.TryParse(args[0], out int capacity) || capacity is < 4 or > 6)
    throw new ArgumentException("Expected capacity 4, 5 or 6");

using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
var token = deadline.Token;
var budget = new RequestBodyBudget(capacity);
var options = new ServerOptions { MaxBodyBytes = 3, BodyBudget = budget };
int calls = 0;
bool release = args.Length == 2 && args[1] == "release";
RetryGate.ReleaseBetweenAttempts = release;

using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var endpoint = (IPEndPoint)listener.LocalEndpoint;
using var a = new TcpClient();
await a.ConnectAsync(endpoint, token);
using var serverA = await listener.AcceptTcpClientAsync(token);
using var b = new TcpClient();
await b.ConnectAsync(endpoint, token);
using var serverB = await listener.AcceptTcpClientAsync(token);
var firstStream = a.GetStream();
var secondStream = b.GetStream();
Task servingA = Serve(serverA, "ab");
Task servingB = Serve(serverB, "xyz");

try
{
    if (release)
    {
        await Head(secondStream, 3);
        RetryGate.CompetitorReady.Wait(token);
    }
    await Head(firstStream, 2);
    RetryGate.Paused.Wait(token);
    if (release) RetryGate.CompetitorGo.Set();
    else await Head(secondStream, 3);
    int second = await Response(secondStream);
    if (second != 100) throw new InvalidDataException("B did not receive Continue");

    // Keep B's entire reservation outstanding while A retries. The external
    // checker also needs the raw balance from deliberately altered builds.
    RetryGate.Resume.Set();
    if (release)
    {
        RetryGate.Again.Wait(token);
        await Finish(secondStream, "xyz");
        await servingB.WaitAsync(token);
        if (budget.Available != capacity) throw new InvalidDataException("B still owns its bytes");
        RetryGate.Retry.Set();
    }
    int first = await Response(firstStream);
    if (first is not (100 or 503)) throw new InvalidDataException("Unexpected decision for A");
    long remaining = budget.Available;
    int attempts = Volatile.Read(ref RetryGate.Attempts);

    if (first == 100) await Finish(firstStream, "ab");
    if (!release) await Finish(secondStream, "xyz");
    await Task.WhenAll(servingA, servingB).WaitAsync(token);
    Console.WriteLine(JsonSerializer.Serialize(new
    {
        capacity, first, second, remaining, attempts, calls, final = budget.Available
    }));
}
finally
{
    RetryGate.CompetitorGo.Set();
    RetryGate.Retry.Set();
    RetryGate.Resume.Set();
}

async Task Serve(TcpClient peer, string expected)
{
    await HttpServer.ServeConnectionAsync(peer.GetStream(), options, (request, _) =>
    {
        Interlocked.Increment(ref calls);
        if (request.Method != "POST" || request.Target != "/" ||
            !request.Body.Span.SequenceEqual(Encoding.ASCII.GetBytes(expected)))
            throw new InvalidDataException("Unexpected buffered request");
        return ValueTask.FromResult(new HttpResponse(200, "ok"u8.ToArray()));
    }, token);
    // ServeConnectionAsync borrows the stream. Publish EOF after its last write.
    peer.Client.Shutdown(SocketShutdown.Send);
}

ValueTask Head(NetworkStream stream, int length) =>
    stream.WriteAsync(Encoding.ASCII.GetBytes("POST / HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n" +
        $"Connection: close\r\nContent-Length: {length}\r\n\r\n"), token);

async Task Finish(NetworkStream stream, string body)
{
    await stream.WriteAsync(Encoding.ASCII.GetBytes(body), token);
    if (await Response(stream) != 200) throw new InvalidDataException("Expected a final 200");
}

async Task<string> Read(NetworkStream stream, int count)
{
    byte[] bytes = new byte[count];
    await stream.ReadExactlyAsync(bytes, token);
    return Encoding.Latin1.GetString(bytes);
}

async Task Require(NetworkStream stream, string expected)
{
    if (await Read(stream, expected.Length) != expected)
        throw new InvalidDataException($"Expected {expected}");
}

async Task<int> Response(NetworkStream stream)
{
    string status = await Read(stream, 12);
    if (status == "HTTP/1.1 100")
    {
        await Require(stream, " Continue\r\n\r\n");
        return 100;
    }
    bool ok = status == "HTTP/1.1 200";
    if (!ok && status != "HTTP/1.1 503") throw new InvalidDataException(status);
    await Require(stream, ok ? " OK\r\nDate: " : " \r\nDate: ");
    string date = await Read(stream, 29);
    if (!DateTime.TryParseExact(date, "R", CultureInfo.InvariantCulture, DateTimeStyles.None, out _))
        throw new InvalidDataException(date);
    await Require(stream, "\r\nConnection: close\r\nContent-Length: " + (ok ? "2\r\n\r\nok" : "0\r\n\r\n"));
    if (await stream.ReadAsync(new byte[1], token) != 0)
        throw new InvalidDataException("Extra response bytes");
    return ok ? 200 : 503;
}
