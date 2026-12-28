using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Text.Unicode;
using Http11;

// #10. Stop retires the connections. A detached handler still owns its
// buffered request until it returns, even across listener generations.
static class GenerationCreditChecks
{
    const int Slots = 8, Size = 65536, Expiries = 16;
    static readonly TimeSpan Watchdog = TimeSpan.FromSeconds(10);
    static readonly HttpResponse Ok = new(200, "ok"u8.ToArray());
    static readonly byte[] Probe = "POST /probe HTTP/1.1\r\nHost: a\r\nContent-Length: 65536\r\nExpect: 100-continue\r\nConnection: close\r\n\r\n"u8.ToArray();
    static readonly byte[] Health = "GET /health HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"u8.ToArray();

    sealed class Wave(int generation)
    {
        public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Full = new(TaskCreationOptions.RunContinuationsAsynchronously);
        readonly CancellationToken[] tokens = new CancellationToken[Slots];
        readonly Task<HttpResponse>[] replies = new Task<HttpResponse>[Slots];
        int entered;
        public int Cancelled => tokens.Count(token => token.IsCancellationRequested);

        byte Marker(int slot) => checked((byte)((generation - 1) * Slots + slot + 1));

        public async Task Upload(TcpClient client, IPEndPoint address, int slot, CancellationToken limit)
        {
            byte[] bytes = new byte[Size + 128];
            if (!Utf8.TryWrite(bytes, CultureInfo.InvariantCulture,
                $"POST /{slot} HTTP/1.1\r\nHost: a\r\nContent-Length: {Size}\r\nConnection: close\r\n\r\n", out int head))
                throw new InvalidDataException("Upload header too large");
            bytes.AsSpan(head, Size).Fill(Marker(slot));
            await client.ConnectAsync(address, limit);
            await client.GetStream().WriteAsync(bytes.AsMemory(0, head + Size), limit);
        }

        public ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            if (request.Path == "/health") return new(Ok);
            int slot = int.Parse(request.Path.AsSpan(1), CultureInfo.InvariantCulture);
            tokens[slot] = token;
            var reply = replies[slot] = Resume(request, slot);
            if (Interlocked.Increment(ref entered) == Slots) Full.SetResult();
            return new(reply);
        }

        async Task<HttpResponse> Resume(HttpRequest request, int slot)
        {
            await Release.Task; // Deliberately ignore cancellation.
            if (request.Body.Length != Size || request.Body.Span.ContainsAnyExcept(Marker(slot)))
                throw new InvalidDataException($"Generation {generation} lost upload {slot}");
            return Ok;
        }

        public async Task Recover(RequestBodyBudget budget, CancellationToken limit)
        {
            Release.SetResult();
            // Observe failures directly, even after the server stopped waiting.
            await Task.WhenAll(replies).WaitAsync(limit);
            while (budget.Available < budget.Capacity) await Task.Delay(1, limit);
        }
    }

    static async Task<int> Read(TcpClient client, int expected, CancellationToken limit)
    {
        byte[] buffer = new byte[1024];
        int count = await client.GetStream().ReadAtLeastAsync(buffer, buffer.Length, false, limit);
        var bytes = buffer.AsSpan(0, count);
        // Every request asks for connection close. Reject any preceding 100.
        if (count == buffer.Length || !(expected switch
        {
            0 => bytes.IsEmpty,
            200 => bytes.StartsWith("HTTP/1.1 200 "u8) && bytes.EndsWith("\r\n\r\nok"u8),
            503 => bytes.StartsWith("HTTP/1.1 503 "u8) && bytes.EndsWith("\r\n\r\n"u8),
            _ => false
        })) throw new InvalidDataException($"Expected status {expected} (zero for silent EOF), got {count} bytes");
        return expected;
    }

    public static async Task Check(TextWriter trace)
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        var address = (IPEndPoint)listener.LocalEndpoint;
        var budget = new RequestBodyBudget(Slots * Size);
        var options = new ServerOptions
        {
            MaxConnections = Slots, MaxBodyBytes = Size, BodyBudget = budget, Metrics = new ServerMetrics(),
            ShutdownTimeout = TimeSpan.FromMilliseconds(150)
        };
        trace.WriteLine("trace \"generation credit\"\n  from scenario 1 seed 0\n  expect holds");
        int tick = 0;
        void Mark(string name, long expected, params int[] values)
        {
            long free = budget.Available;
            if (free != expected) throw new InvalidDataException($"{name} expected {expected} free bytes, got {free}");
            trace.WriteLine($"  {name}({string.Join(", ", values)}, {free}) {++tick}");
        }

        async Task<int> ProbeStatus(byte[] head, int expected, CancellationToken limit)
        {
            using var peer = new TcpClient();
            await peer.ConnectAsync(address, limit);
            await peer.GetStream().WriteAsync(head, limit);
            return await Read(peer, expected, limit);
        }

        Wave previous = null;
        for (int i = 1; i <= Expiries + 1; i++)
        {
            using var timer = new CancellationTokenSource(Watchdog);
            var limit = timer.Token;
            using var stop = new CancellationTokenSource();
            var wave = new Wave(i);
            var peers = Enumerable.Range(0, Slots).Select(_ => new TcpClient()).ToArray();
            var host = HttpServer.ListenGracefullyAsync(listener.Server, options, wave.Handle, stop.Token);
            try
            {
                if (previous != null)
                {
                    Mark("refused", 0, i - 1, await ProbeStatus(Probe, 503, limit));
                    Mark("health", 0, i - 1, await ProbeStatus(Health, 200, limit));
                    await previous.Recover(budget, limit);
                    Mark("recovered", budget.Capacity, i - 1);
                }
                await Task.WhenAll(peers.Select((peer, slot) => wave.Upload(peer, address, slot, limit)));
                await wave.Full.Task.WaitAsync(limit);
                if (budget.Available != 0 || wave.Cancelled != 0)
                    throw new InvalidDataException($"Generation {i} did not hold all eight bodies");
                if (i <= Expiries)
                {
                    Mark("held", 0, i);
                    stop.Cancel();
                    if (await host.WaitAsync(limit) != ShutdownResult.TimedOut || wave.Cancelled != Slots)
                        throw new InvalidDataException($"Generation {i} did not cancel every handler");
                    if (options.Metrics.ListenerCount(ListenerOutcome.TimedOut) != i ||
                        options.Metrics.ListenerCount(ListenerOutcome.Drained) != 0)
                        throw new InvalidDataException($"Generation {i} expected one timeout per listener");
                    var eofs = await Task.WhenAll(peers.Select(peer => Read(peer, 0, limit)));
                    Mark("expired", 0, i, wave.Cancelled, eofs.Length);
                    previous = wave;
                }
                else
                {
                    await wave.Recover(budget, limit);
                    var replies = await Task.WhenAll(peers.Select(peer => Read(peer, 200, limit)));
                    // Send the clients' FINs before stop so the server can finish draining.
                    foreach (var peer in peers) peer.Dispose();
                    stop.Cancel();
                    if (await host.WaitAsync(limit) != ShutdownResult.Drained)
                        throw new InvalidDataException("Final listener did not drain");
                    if (options.Metrics.ListenerCount(ListenerOutcome.Drained) != 1 ||
                        options.Metrics.ListenerCount(ListenerOutcome.TimedOut) != Expiries)
                        throw new InvalidDataException("Final drain changed earlier listener outcomes");
                    Mark("drained", budget.Capacity, replies.Length);
                }
            }
            catch
            {
                previous?.Release.TrySetResult();
                wave.Release.TrySetResult();
                throw;
            }
            finally
            {
                foreach (var peer in peers) peer.Dispose();
                stop.Cancel();
                await host.WaitAsync(Watchdog);
            }
        }
    }
}
