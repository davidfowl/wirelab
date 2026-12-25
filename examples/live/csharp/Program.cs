using System.Buffers;
using System.Globalization;
using System.Text.Unicode;
using Http11;

int writeMs = 0, eventCount = 0;
if (args.Length is < 5 or > 7 ||
    !int.TryParse(args[0], out var port) || port is < 1 or > 65535 ||
    !int.TryParse(args[1], out var slots) || slots is < 1 or > 16384 ||
    !int.TryParse(args[2], out var eventMs) || eventMs < 1 ||
    !int.TryParse(args[3], out var pollMs) || pollMs < 1 ||
    !int.TryParse(args[4], out var graceMs) || graceMs < 1 ||
    (args.Length >= 6 && (!int.TryParse(args[5], NumberStyles.None, CultureInfo.InvariantCulture, out writeMs)
                         || writeMs is < 1 or > 86_400_000)) ||
    (args.Length == 7 && (!int.TryParse(args[6], NumberStyles.None, CultureInfo.InvariantCulture, out eventCount)
                         || eventCount is < 1 or > 1_000_000)))
{
    Console.Error.WriteLine("Usage: Live PORT SLOT_COUNT EVENT_MS POLL_MS GRACE_MS [WRITE_MS [EVENT_COUNT]]");
    return 1;
}

var options = new ServerOptions
{
    Port = port,
    MaxConnections = slots,
    ShutdownTimeout = TimeSpan.FromMilliseconds(graceMs),
    UpgradeProtocol = "echo"
};
// A single absolute budget covers every event and the last chunk.
if (writeMs != 0) options = options with { WriteTimeout = TimeSpan.FromMilliseconds(writeMs) };
using var stop = new CancellationTokenSource();
var messages = new Messages(TimeSpan.FromMilliseconds(pollMs), stop.Token);
var listener = HttpServer.ListenGracefullyAsync(options, HandleAsync, stop.Token);
if (listener.IsCompleted) await listener;
Console.WriteLine("ready");
while (Console.ReadLine() is string line && line != "stop") { }
stop.Cancel();
Console.WriteLine($"stopped {await listener}");
return 0;

async ValueTask<HttpResponse> HandleAsync(HttpRequest request, HttpRequestBody body, CancellationToken token)
{
    // The duplex writer owns the remaining upload. Draining it here would
    // deadlock a client waiting for the first echo before sending more.
    if (request is { Method: "POST", Path: "/duplex" })
        return HttpResponse.Duplex(static (input, output, _) =>
            EchoAsync(input.ReadAsync, output.WriteAsync, output.FlushAsync));
    if (request is { Method: "POST", Path: "/message" })
        return await messages.PublishAsync(body);

    await body.DrainAsync();
    if (request.Method != "GET") return new(404);
    switch (request.Path)
    {
        case "/events":
        case "/events/padded":
            bool padded = request.Path == "/events/padded";
            var response = HttpResponse.Stream((output, deadline) => EventsAsync(output, deadline, padded));
            response.Headers.Add(new("Content-Type", "text/event-stream"));
            return response;
        case "/poll":
            return await messages.PollAsync(request.QueryString, token);
        case "/upgrade" when request.UpgradeProtocol == "echo":
            return HttpResponse.AcceptUpgrade(static (channel, _) =>
                EchoAsync(channel.ReadAsync, channel.WriteAsync, channel.FlushAsync));
        default:
            return new(404);
    }
}

async ValueTask EventsAsync(HttpResponseBody output, CancellationToken deadline, bool padded)
{
    using var wait = CancellationTokenSource.CreateLinkedTokenSource(stop.Token, deadline);
    // SSE ignores comment lines. Reuse the same prefix to exercise a slow reader.
    const int Padding = 32 * 1024;
    int prefix = padded ? Padding + 2 : 0;
    byte[] frame = new byte[prefix + "data: "u8.Length + 19 + 2];
    if (padded)
    {
        frame[0] = (byte)':';
        frame.AsSpan(1, Padding).Fill((byte)'x');
        frame[prefix - 1] = (byte)'\n';
    }
    for (long number = 0; !stop.IsCancellationRequested; number++)
    {
        if (!Utf8.TryWrite(frame.AsSpan(prefix), CultureInfo.InvariantCulture, $"data: {number}\n\n", out var size))
            throw new InvalidOperationException("Event exceeded frame capacity");
        await output.WriteAsync(frame.AsMemory(0, prefix + size));
        await output.FlushAsync();
        // Let the library send the final chunk immediately after event N.
        if (number + 1 == eventCount) return;
        try { await Task.Delay(eventMs, wait.Token); }
        catch (OperationCanceledException) when (stop.IsCancellationRequested && !deadline.IsCancellationRequested)
        {
            // A normal return lets the library emit the last chunk (RFC 9112 §7.1).
            return;
        }
    }
}

static async ValueTask EchoAsync(Func<Memory<byte>, ValueTask<int>> read,
    Func<ReadOnlyMemory<byte>, ValueTask> write, Func<ValueTask> flush)
{
    var bytes = ArrayPool<byte>.Shared.Rent(8192);
    try
    {
        int size;
        while ((size = await read(bytes)) != 0)
        {
            await write(bytes.AsMemory(0, size));
            await flush();
        }
    }
    finally { ArrayPool<byte>.Shared.Return(bytes, clearArray: true); }
}
