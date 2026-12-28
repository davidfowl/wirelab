using System.Buffers;
using Http11;

const int Peers = 8;
if (args.Length != 3 || !int.TryParse(args[0], out int port) || port is < 1 or > 65535 ||
    !int.TryParse(args[1], out int size) || size is not (1_048_576 or 16_777_216) ||
    args[2] is not ("buffered" or "streaming"))
    throw new ArgumentException("Expected PORT SIZE_BYTES (1 or 16 MiB) buffered|streaming");

bool streaming = args[2] == "streaming";
var budget = new RequestBodyBudget(Peers * (long)size);
var options = new ServerOptions { Port = port, MaxBodyBytes = size, BodyBudget = budget };
var ok = new HttpResponse(200, "ok"u8.ToArray());
var sync = new Lock();
var wave = new Wave();
int handlers = 0;

static byte Id(string target) =>
    target.Length == 9 && target.StartsWith("/upload?", StringComparison.Ordinal) && target[^1] is >= '1' and <= '8'
        ? (byte)(target[^1] - '0') : (byte)0;

ValueTask<HttpResponse> Buffered(ProjectedRequest request, CancellationToken token)
{
    byte id = Id(request.Target);
    if (id == 0 || request.Body.Length != size || request.Body.Span.IndexOfAnyExcept(id) >= 0)
        return new(new HttpResponse(400));
    return Enter(id, token);
}

async ValueTask<HttpResponse> Streaming(ProjectedRequest request, HttpRequestBody body, CancellationToken token)
{
    byte id = Id(request.Target);
    if (id == 0) return new HttpResponse(400);
    const int Block = 16 * 1024;
    byte[] scratch = ArrayPool<byte>.Shared.Rent(Block);
    try
    {
        int total = 0;
        while (true)
        {
            int n = await body.ReadAsync(scratch.AsMemory(0, Block));
            if (n == 0) break;
            if (n > size - total || scratch.AsSpan(0, n).IndexOfAnyExcept(id) >= 0)
                return new HttpResponse(400);
            total += n;
        }
        if (!body.IsComplete || total != size) return new HttpResponse(400);
    }
    finally
    {
        ArrayPool<byte>.Shared.Return(scratch, clearArray: true);
    }
    return await Enter(id, token);
}

ValueTask<HttpResponse> Enter(byte id, CancellationToken token)
{
    lock (sync)
    {
        int bit = 1 << (id - 1);
        if ((wave.Seen & bit) != 0 || wave.Release.Task.IsCompleted) return new(new HttpResponse(409));
        var pending = Hold(wave, token);
        Interlocked.Increment(ref handlers);
        Volatile.Write(ref wave.Seen, wave.Seen | bit);
        return pending;
    }
}

async ValueTask<HttpResponse> Hold(Wave current, CancellationToken token)
{
    await current.Release.Task.WaitAsync(token);
    Interlocked.Increment(ref current.Returned);
    return ok;
}

void Sample()
{
    long free = budget.Available;
    if (streaming && free != budget.Capacity)
        throw new InvalidOperationException("Streaming consumed buffered credit");
    long allocated = GC.GetTotalAllocatedBytes(true);
    long heap = GC.GetTotalMemory(false);
    Console.WriteLine($$"""{"free":{{free}},"allocated":{{allocated}},"heap":{{heap}},"gc":[{{GC.CollectionCount(0)}},{{GC.CollectionCount(1)}},{{GC.CollectionCount(2)}}],"handlers":{{Volatile.Read(ref handlers)}}}""");
}

using var stop = new CancellationTokenSource();
var upload = streaming
    ? Endpoint.Streaming("POST", "/upload", HeaderProjection.None, Streaming, maxConcurrentRequests: Peers)
    : Endpoint.Buffered("POST", "/upload", HeaderProjection.None, Buffered, maxConcurrentRequests: Peers);
var plan = new EndpointPlan(options, [
    upload,
    Endpoint.Buffered("GET", "/health", HeaderProjection.None, (_, _) => new(ok), maxBodyBytes: 0)
]);
var server = plan.ListenGracefullyAsync(stop.Token);
if (server.IsCompleted) throw new InvalidOperationException($"Listener stopped: {await server}");
Console.WriteLine("ready");
try
{
    while (Console.ReadLine() is { } command)
    {
        switch (command)
        {
            case "sample":
                break;
            case "held":
                if (wave.Release.Task.IsCompleted ||
                    !SpinWait.SpinUntil(() => Volatile.Read(ref wave.Seen) == (1 << Peers) - 1, options.HandlerTimeout) ||
                    budget.Available != (streaming ? budget.Capacity : 0))
                    throw new InvalidOperationException("Expected eight held handlers and the matching body credit");
                break;
            case "release":
                if (Volatile.Read(ref wave.Seen) != (1 << Peers) - 1 || !wave.Release.TrySetResult())
                    throw new InvalidOperationException("Expected a full, unreleased wave");
                break;
            case "free":
                // Reservations survive handler return until the response finishes.
                if (!wave.Release.Task.IsCompleted || !SpinWait.SpinUntil(() =>
                    Volatile.Read(ref wave.Returned) == Peers && budget.Available == budget.Capacity,
                    options.WriteTimeout))
                    throw new InvalidOperationException("Expected eight completed handlers and a full refund");
                lock (sync) wave = new Wave();
                break;
            default:
                throw new ArgumentException("Expected sample, held, release or free");
        }
        Sample();
    }
}
finally
{
    stop.Cancel();
    wave.Release.TrySetResult();
    if (await server != ShutdownResult.Drained) throw new TimeoutException("Listener did not drain");
}

sealed class Wave
{
    public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public int Seen, Returned;
}
