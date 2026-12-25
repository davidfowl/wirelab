#nullable enable
using System.Text;
using Http11;

namespace Simulation;

// RFC 9110 §§7.8 and 9.3.6. The HTTP request ends before the new
// protocol starts. The read that finds the boundary can span both.
static class SwitchScheduleChecks
{
    enum Finish { Echo, Cancel, Expire, OwnerError }

    static bool Run(int seed, bool tunnel, Finish finish)
    {
        string name = tunnel ? "CONNECT" : "Upgrade";
        var random = new Random(seed);
        var context = new ScheduleContext();
        var clock = new ManualClock();
        using var peer = new ScriptedStream();
        using var stop = new CancellationTokenSource();
        var options = new ServerOptions
        {
            TimeProvider = clock, Metrics = new(), TunnelAuthority = "example.org:443",
            UpgradeMethods = ["POST"], UpgradeProtocol = "chat", AllowUpgradeWithBody = true,
        };
        string upload = random.Next(2) == 0 ? "Content-Length: 3\r\n\r\nabc" :
            "Transfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\nX-End: done\r\n\r\n";
        byte[] request = Encoding.ASCII.GetBytes(tunnel
            ? "CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\n\r\n"
            : "POST / HTTP/1.1\r\nHost: example.org\r\nConnection: Upgrade\r\nUpgrade: Chat\r\n" + upload);
        byte[] data = new byte[random.Next(3, 81)];
        random.NextBytes(data);
        // Deliberately exercise both endpoints as well as a random split.
        int prefix = (seed / 8 % 3) switch
        {
            0 => data.Length,
            1 => 0,
            _ => random.Next(1, data.Length),
        };
        int width = random.Next(1, 12);
        int calls = 0, owners = 0, committed = 0, flushes = 0, received = 0;
        ServerHandoff? saved = null;
        bool wrongRequest = false;

        void Require(bool ok, string rule)
        {
            if (!ok) throw new InvalidDataException($"seed {seed}: {name} {rule} ({finish}, prefix {prefix})");
        }

        async ValueTask Own(ServerHandoff channel, CancellationToken token)
        {
            owners++;
            saved = channel;
            committed = peer.Written.Length;
            flushes = peer.Flushes;
            await Task.Yield();
            if (finish == Finish.OwnerError) throw new InvalidOperationException("declined after switch");
            var buffer = new byte[width];
            while (await channel.ReadAsync(buffer) is int n && n > 0)
            {
                received += n;
                if (received > data.Length) break;
                await channel.WriteAsync(buffer.AsMemory(0, n));
            }
        }

        var previous = SynchronizationContext.Current;
        try
        {
            SynchronizationContext.SetSynchronizationContext(context);
            peer.HoldWrites();
            Task serving = HttpServer.ServeConnectionAsync(peer, options, (req, _) =>
            {
                calls++;
                wrongRequest = tunnel ? req.Method != "CONNECT" || !req.Body.IsEmpty :
                    req.UpgradeProtocol != "chat" || !req.Body.Span.SequenceEqual("abc"u8);
                return ValueTask.FromResult(tunnel ? HttpResponse.AcceptTunnel(Own) : HttpResponse.AcceptUpgrade(Own));
            }, stop.Token);
            // Keep the last delimiter and a variable amount of opaque input
            // together. All earlier fragments must leave dispatch pending.
            int split = random.Next(request.Length);
            for (int pos = 0; pos < split;)
            {
                int size = random.Next(1, split - pos + 1);
                peer.Feed(request.AsSpan(pos, size));
                pos += size;
                context.Drain(random);
                Require(calls == 0 && !serving.IsCompleted, "dispatch before the complete request");
            }
            peer.Feed([.. request.AsSpan(split), .. data.AsSpan(0, prefix)]);
            context.Drain(random);
            clock.Advance(options.HandoffTimeout - TimeSpan.FromTicks(1));
            context.Drain(random);
            Require(calls == 1 && !wrongRequest, "wrong request at dispatch");
            Require(!serving.IsCompleted && owners == 0 && peer.Written.Length == 0, "ownership before commitment");
            if (finish == Finish.Expire) clock.Advance(TimeSpan.FromTicks(1));
            if (finish == Finish.Cancel) stop.Cancel();
            context.Drain(random);
            peer.ReleaseWrites();
            context.Drain(random);
            for (int pos = prefix; pos < data.Length;)
            {
                int size = random.Next(1, data.Length - pos + 1);
                peer.Feed(data.AsSpan(pos, size));
                pos += size;
                context.Drain(random);
            }
            peer.End();
            context.Drain(random);
            Require(serving.IsCompleted && calls == 1, "connection did not retire once");
            var expected = finish switch
            {
                Finish.Cancel => ExchangeOutcome.Cancelled,
                Finish.Expire => ExchangeOutcome.HandoffTimeout,
                Finish.OwnerError => ExchangeOutcome.ApplicationFailed,
                _ => ExchangeOutcome.Completed,
            };
            foreach (ExchangeOutcome outcome in Enum.GetValues<ExchangeOutcome>())
                Require(options.Metrics[outcome] == (expected == outcome ? 1 : 0), $"wrong {outcome} count");
            byte[] bytes = peer.Written;
            if (finish is Finish.Cancel or Finish.Expire)
            {
                Require(serving.IsCanceled && owners == 0 && bytes.Length == 0 && peer.Flushes == 0, "owner or bytes after cancellation");
                return false;
            }
            Require(owners == 1 && saved != null, "missing or duplicate owner");
            Require(flushes == 1, "ownership before the switching flush");
            string head = Encoding.ASCII.GetString(bytes, 0, committed);
            Require(tunnel
                ? head.StartsWith("HTTP/1.1 200 OK\r\nDate: ", StringComparison.Ordinal) &&
                  head.Length == "HTTP/1.1 200 OK\r\nDate: ".Length + 29 + 4 && head.EndsWith("\r\n\r\n")
                : head == "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: chat\r\n\r\n",
                "switching head");
            if (finish == Finish.Echo)
                Require(serving.IsCompletedSuccessfully && received == data.Length &&
                    bytes.AsSpan(committed).SequenceEqual(data), "handoff lost bytes");
            else
                Require(serving.Exception?.InnerException is IOException && bytes.Length == committed,
                    "an owner failure appended HTTP bytes or was swallowed");
            try
            {
                saved!.FlushAsync().GetAwaiter().GetResult();
                throw new InvalidDataException($"seed {seed}: stale {name} owner");
            }
            catch (ObjectDisposedException) { }
            return prefix > 0 && finish == Finish.Echo;
        }
        finally { SynchronizationContext.SetSynchronizationContext(previous); }
    }

    internal static void Check(int count)
    {
        int[,] cases = new int[2, 4];
        int[] buffered = new int[2];
        for (int seed = 0; seed < count; seed++)
        {
            int protocol = seed % 2;
            var finish = (Finish)(seed / 2 % 4);
            if (Run(seed, protocol == 0, finish)) buffered[protocol]++;
            cases[protocol, (int)finish]++;
        }
        for (int i = 0; i < 2; i++)
        {
            string name = i == 0 ? "CONNECT" : "Upgrade";
            if (count >= 500 && (buffered[i] == 0 || buffered[i] == cases[i, 0]))
                throw new InvalidDataException($"Missing buffered or unbuffered {name} echo");
            Console.WriteLine($"{name}: {cases[i, 0]} echoes ({buffered[i]} with read-ahead), " +
                $"{cases[i, 1]} host cancels, {cases[i, 2]} handoff deadlines, {cases[i, 3]} owner errors");
        }
    }
}
