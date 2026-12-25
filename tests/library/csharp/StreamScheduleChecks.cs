using System.Diagnostics;
using System.Text;
using Http11;

namespace Simulation;

// The streaming API under a seeded schedule. The handler reads the upload a
// piece at a time and writes the reply a piece at a time. Between pieces it
// waits for the test, so the seed decides how reads, writes, the clock, a
// stalled reader and a cancel interleave. Rules, not expected bytes.
static class StreamScheduleChecks
{
    sealed class Scenario
    {
        readonly Random random;
        readonly int seed;
        readonly ManualClock clock = new();
        readonly ScriptedStream peer = new();
        readonly ScheduleContext context = new();
        readonly CancellationTokenSource host = new();
        readonly ServerOptions options;
        readonly byte[] wire;
        readonly List<(int HeadEnd, int End)> spans = [];
        readonly List<byte[]> uploads = [];
        readonly List<byte[]> replies = [];
        readonly List<bool> sized = [];
        readonly StringBuilder trace = new();
        readonly int thread = Environment.CurrentManagedThreadId;
        Task serving = Task.CompletedTask;
        TaskCompletionSource<bool>? gate;
        CancellationToken gateToken;
        int invoked, finished, sent, active = -1;
        bool cancelled, left;
        string? problem;
        internal int Steps, Reads, Writes;
        internal int Invoked => invoked;
        internal int Finished => finished;

        internal Scenario(int seed)
        {
            this.seed = seed;
            random = new Random(seed);
            options = new ServerOptions
            {
                TimeProvider = clock,
                HeaderTimeout = TimeSpan.FromSeconds(10), BodyTimeout = TimeSpan.FromSeconds(20),
                HandlerTimeout = TimeSpan.FromSeconds(40), WriteTimeout = TimeSpan.FromSeconds(15),
            };
            var bytes = new List<byte>();
            int requests = random.Next(1, 4);
            for (int i = 0; i < requests; i++)
            {
                byte[] upload = Pattern(i, random.Next(4) == 0 ? 0 : random.Next(1, 60));
                uploads.Add(upload);
                replies.Add(Pattern(i + 11, random.Next(4) == 0 ? 0 : random.Next(1, 60)));
                sized.Add(random.Next(2) == 0);
                bool chunked = upload.Length > 0 && random.Next(2) == 0;
                var head = new StringBuilder($"POST /{i} HTTP/1.1\r\nHost: x\r\n");
                head.Append(chunked ? "Transfer-Encoding: chunked\r\n\r\n" : $"Content-Length: {upload.Length}\r\n\r\n");
                bytes.AddRange(Encoding.ASCII.GetBytes(head.ToString()));
                int headEnd = bytes.Count;
                if (chunked)
                {
                    for (int at = 0; at < upload.Length;)
                    {
                        int size = random.Next(1, upload.Length - at + 1);
                        bytes.AddRange(Encoding.ASCII.GetBytes($"{size:x}\r\n"));
                        bytes.AddRange(upload.AsSpan(at, size).ToArray());
                        bytes.AddRange("\r\n"u8.ToArray());
                        at += size;
                    }
                    bytes.AddRange("0\r\n\r\n"u8.ToArray());
                }
                else bytes.AddRange(upload);
                spans.Add((headEnd, bytes.Count));
            }
            wire = [.. bytes];
        }

        static byte[] Pattern(int salt, int length)
        {
            byte[] data = new byte[length];
            for (int j = 0; j < length; j++) data[j] = (byte)('a' + (salt * 5 + j) % 26);
            return data;
        }

        Exception Fail(string what) =>
            new InvalidDataException($"seed {seed}: {what}\n  steps:{trace}\n  at {clock.Elapsed}, fed {sent} of {wire.Length}, " +
                $"invoked {invoked}, finished {finished}, wrote {peer.Written.Length} bytes");

        // The handler stops here until the test lets it go on.
        Task Pause(CancellationToken token)
        {
            if (Environment.CurrentManagedThreadId != thread) problem ??= "the handler ran on another thread";
            var waiting = gate = new TaskCompletionSource<bool>();
            gateToken = token;
            token.UnsafeRegister(static (state, token) => ((TaskCompletionSource<bool>)state!).TrySetCanceled(token), waiting);
            return waiting.Task;
        }

        async ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken token)
        {
            if (active >= 0) problem ??= "two handlers at once";
            if (cancelled) problem ??= "a handler started after the host cancelled";
            int index = invoked++;
            active = index;
            if (request.Path != $"/{index}") problem ??= $"handler {index} got {request.Path}";
            if (sent < spans[index].HeadEnd) problem ??= $"handler {index} ran before its head was complete";
            var upload = new List<byte>();
            byte[] buffer = new byte[random.Next(1, 32)];
            // Sometimes answer before reading, sometimes drain, mostly read it all.
            int style = random.Next(6);
            if (style == 0) await body.DrainAsync();
            else if (style != 1)
            {
                while (true)
                {
                    await Pause(token);
                    int n = await body.ReadAsync(buffer);
                    if (n == 0) break;
                    Reads++;
                    upload.AddRange(buffer.AsSpan(0, n).ToArray());
                    // A read can only return bytes the client has sent.
                    if (upload.Count > Math.Max(0, sent - spans[index].HeadEnd)) problem ??= $"handler {index} read bytes that were never sent";
                    if (!upload.ToArray().AsSpan().SequenceEqual(uploads[index].AsSpan(0, Math.Min(upload.Count, uploads[index].Length))) || upload.Count > uploads[index].Length)
                        problem ??= $"handler {index} read the wrong bytes";
                }
                if (upload.Count != uploads[index].Length) problem ??= $"handler {index} saw the upload end after {upload.Count} of {uploads[index].Length} bytes";
            }
            await Pause(token);
            byte[] reply = replies[index];
            return HttpResponse.Stream(async (output, stop) =>
            {
                for (int at = 0; at < reply.Length;)
                {
                    await Pause(stop);
                    int size = random.Next(1, reply.Length - at + 1);
                    await output.WriteAsync(reply.AsMemory(at, size));
                    Writes++;
                    at += size;
                }
                await Pause(stop);
                finished++;
                active = -1;
            }, sized[index] ? reply.Length : null);
        }

        void Settle()
        {
            context.Drain(random);
            if (gate is { Task.IsCompleted: true }) gate = null;
            if (problem is not null) throw Fail(problem);
            CheckOutput();
        }

        // Each complete reply is a 200 whose body is exactly what that
        // handler produced, in order. Only the last may be an error or cut short.
        void CheckOutput()
        {
            byte[] written = peer.Written;
            int at = 0, good = 0;
            while (at < written.Length)
            {
                int headEnd = written.AsSpan(at).IndexOf("\r\n\r\n"u8);
                if (headEnd < 0) break;
                string head = Encoding.ASCII.GetString(written, at, headEnd);
                if (!head.StartsWith("HTTP/1.1 ")) throw Fail("a reply does not start with a status line");
                int status = int.Parse(head.AsSpan(9, 3));
                int? length = null;
                bool chunked = false;
                foreach (string line in head.Split("\r\n"))
                {
                    if (line.StartsWith("Content-Length:", StringComparison.OrdinalIgnoreCase)) length = int.Parse(line[15..]);
                    if (line.StartsWith("Transfer-Encoding:", StringComparison.OrdinalIgnoreCase)) chunked = line.Contains("chunked");
                }
                int bodyAt = at + headEnd + 4;
                if (status != 200)
                {
                    if (bodyAt + (length ?? 0) < written.Length) throw Fail($"bytes follow a {status} reply");
                    break;
                }
                if (good >= replies.Count) throw Fail("more replies than requests");
                byte[] expected = replies[good];
                var body = new List<byte>();
                int next;
                bool complete;
                if (chunked)
                {
                    (complete, next) = Dechunk(written, bodyAt, body);
                }
                else
                {
                    int have = Math.Min(length ?? 0, written.Length - bodyAt);
                    body.AddRange(written.AsSpan(bodyAt, have).ToArray());
                    complete = have == (length ?? 0);
                    next = bodyAt + have;
                    if (length != expected.Length) throw Fail($"reply {good} declares {length} bytes, not {expected.Length}");
                }
                if (body.Count > expected.Length || !body.ToArray().AsSpan().SequenceEqual(expected.AsSpan(0, body.Count)))
                    throw Fail($"reply {good} carries the wrong bytes");
                if (!complete) break;
                if (body.Count != expected.Length) throw Fail($"reply {good} ended after {body.Count} of {expected.Length} bytes");
                good++;
                at = next;
            }
            if (good > invoked) throw Fail($"{good} replies for {invoked} handler calls");
        }

        (bool Complete, int Next) Dechunk(byte[] written, int at, List<byte> body)
        {
            while (true)
            {
                int lineEnd = written.AsSpan(at).IndexOf("\r\n"u8);
                if (lineEnd < 0) return (false, at);
                int size = Convert.ToInt32(Encoding.ASCII.GetString(written, at, lineEnd), 16);
                at += lineEnd + 2;
                if (size == 0)
                {
                    if (written.Length - at < 2) return (false, at);
                    if (written[at] != '\r' || written[at + 1] != '\n') throw Fail("a chunked reply has trailers we did not send");
                    return (true, at + 2);
                }
                int have = Math.Min(size, written.Length - at);
                body.AddRange(written.AsSpan(at, have).ToArray());
                at += have;
                if (have < size || written.Length - at < 2) return (false, at);
                if (written[at] != '\r' || written[at + 1] != '\n') throw Fail("a chunk does not end with CRLF");
                at += 2;
            }
        }

        void Step()
        {
            Steps++;
            var actions = new List<(string Name, Action Run)>();
            if (sent < wire.Length && !left)
                for (int twice = 0; twice < 2; twice++) actions.Add(("feed", () =>
                {
                    int size = random.Next(1, Math.Min(wire.Length - sent, 40) + 1);
                    sent += size;
                    peer.Feed(wire.AsSpan(sent - size, size));
                }));
            actions.Add(("wait", () => clock.Advance(TimeSpan.FromMilliseconds(random.Next(12) == 0 ? random.Next(45_000) : random.Next(600)))));
            if (gate is { } waiting)
                for (int twice = 0; twice < 2; twice++) actions.Add(("go", () => { gate = null; waiting.TrySetResult(true); }));
            if (random.Next(8) == 0) actions.Add(("hold", peer.HoldWrites));
            if (random.Next(4) == 0) actions.Add(("release", peer.ReleaseWrites));
            if (!left && random.Next(sent == wire.Length ? 4 : 20) == 0) actions.Add(("leave", () => { left = true; peer.End(); }));
            if (!cancelled && random.Next(30) == 0) actions.Add(("cancel", () => { cancelled = true; host.Cancel(); }));
            var (name, run) = actions[random.Next(actions.Count)];
            trace.Append(' ').Append(name);
            run();
            Settle();
        }

        internal void Run()
        {
            var previous = SynchronizationContext.Current;
            SynchronizationContext.SetSynchronizationContext(context);
            try
            {
                serving = HttpServer.ServeConnectionAsync(peer, options, Handle, host.Token);
                Settle();
                int steps = random.Next(1, 80);
                for (int i = 0; i < steps && !serving.IsCompleted; i++) Step();
                trace.Append(" |");
                for (int i = 0; i < 12 && !serving.IsCompleted; i++)
                {
                    clock.Advance(TimeSpan.FromSeconds(41));
                    Settle();
                }
                if (!serving.IsCompleted) throw Fail("the connection is still open eight minutes after the last event");
                if (serving.IsFaulted && serving.Exception!.InnerException is not (OperationCanceledException or IOException))
                    throw Fail($"the connection ended with {serving.Exception!.InnerException}");
                CheckOutput();
            }
            finally { SynchronizationContext.SetSynchronizationContext(previous); }
        }
    }

    public static void Check(int seeds)
    {
        long start = Stopwatch.GetTimestamp();
        long steps = 0, invoked = 0, finished = 0, reads = 0, writes = 0;
        for (int seed = 0; seed < seeds; seed++)
        {
            var scenario = new Scenario(seed);
            scenario.Run();
            steps += scenario.Steps;
            invoked += scenario.Invoked;
            finished += scenario.Finished;
            reads += scenario.Reads;
            writes += scenario.Writes;
        }
        if (finished < seeds / 3 || reads < seeds || writes < seeds)
            throw new InvalidDataException($"only {invoked} handler calls, {finished} finished replies, {reads} reads and {writes} writes in {seeds} runs");
        Console.WriteLine($"Scheduled {seeds} seeded streaming connections on one thread: {steps} steps, {invoked} handler calls, " +
            $"{reads} upload reads, {writes} reply writes, {finished} finished replies, in {Stopwatch.GetElapsedTime(start).TotalSeconds:F1} s");
    }
}
