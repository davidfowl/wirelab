using Http11;

const int Peers = 8;
if (args.Length != 2 || !int.TryParse(args[0], out int port) || port is < 1 or > 65535 ||
    !int.TryParse(args[1], out int size) || size is not (1_048_576 or 16_777_216))
    throw new ArgumentException("Expected PORT SIZE_BYTES (1 or 16 MiB)");

var budget = new RequestBodyBudget(Peers * (long)size);
var options = new ServerOptions { Port = port, MaxBodyBytes = size, BodyBudget = budget };
var ok = new HttpResponse(200, "ok"u8.ToArray());
var sync = new Lock();
var wave = new Wave();
int handlers = 0;

// Validate synchronously so the gate's continuation never captures a request.
ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
{
    if (request.Method == "GET" && request.Target == "/health") return new(ok);
    if (request.Method != "POST" || request.Target is not ['/', >= '1' and <= '8'])
        return new(new HttpResponse(404));
    int id = request.Target[1] - '0';
    if (request.Body.Length != size || request.Body.Span.IndexOfAnyExcept((byte)id) >= 0)
        return new(new HttpResponse(400));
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
    long allocated = GC.GetTotalAllocatedBytes(true);
    long heap = GC.GetTotalMemory(false);
    Console.WriteLine($$"""{"free":{{free}},"allocated":{{allocated}},"heap":{{heap}},"gc":[{{GC.CollectionCount(0)}},{{GC.CollectionCount(1)}},{{GC.CollectionCount(2)}}],"handlers":{{Volatile.Read(ref handlers)}}}""");
}

using var stop = new CancellationTokenSource();
var server = HttpServer.ListenGracefullyAsync(options, Handle, stop.Token);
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
                    budget.Available != 0)
                    throw new InvalidOperationException("Expected eight held bodies");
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
