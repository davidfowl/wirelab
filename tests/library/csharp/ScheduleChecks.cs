using System.Diagnostics;
using System.Text;
using Http11;

namespace Simulation;

// Work the server posts to "another thread" lands here instead. The test
// picks which ready piece runs next, so one seed fixes the whole schedule.
sealed class ScheduleContext : SynchronizationContext
{
    readonly List<(SendOrPostCallback Work, object? State)> ready = [];

    public override void Post(SendOrPostCallback work, object? state) { lock (ready) ready.Add((work, state)); }
    public override void Send(SendOrPostCallback work, object? state) => work(state);
    public override SynchronizationContext CreateCopy() => this;

    public int Drain(Random random)
    {
        int ran = 0;
        while (true)
        {
            (SendOrPostCallback Work, object? State) next;
            lock (ready)
            {
                if (ready.Count == 0) return ran;
                int pick = random.Next(ready.Count);
                next = ready[pick];
                ready.RemoveAt(pick);
            }
            next.Work(next.State);
            ran++;
        }
    }
}

// One connection, several actors: a client that sends in pieces, stalls,
// stops reading or leaves; a handler that answers late, fails or never
// answers; a clock; and a host that cancels. A seed picks every step.
// The checks are rules that must hold on every schedule, not expected bytes.
static class ScheduleChecks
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
        readonly List<int> ends = [];
        readonly List<byte[]> bodies = [];
        readonly int thread = Environment.CurrentManagedThreadId;
        readonly StringBuilder trace = new();
        Task serving = Task.CompletedTask;
        TaskCompletionSource<HttpResponse>? handler;
        int handlerIndex = -1, invoked, answered, sent, replies;
        TimeSpan handlerAt, answeredAt;
        string? problem;
        bool cancelled, left;
        internal int Steps, Posted;
        internal int Invoked => invoked;
        internal int Answered => answered;
        internal bool Cancelled => cancelled;
        internal bool Faulted => serving.IsFaulted || serving.IsCanceled;

        internal Scenario(int seed)
        {
            this.seed = seed;
            random = new Random(seed);
            // Four different limits. With equal ones a timer left over from
            // an earlier phase can stand in for one that was never set.
            options = new ServerOptions
            {
                TimeProvider = clock,
                HeaderTimeout = TimeSpan.FromSeconds(10), BodyTimeout = TimeSpan.FromSeconds(20),
                HandlerTimeout = TimeSpan.FromSeconds(40), WriteTimeout = TimeSpan.FromSeconds(15),
            };
            peer.WriteAbandoned = () =>
            {
                // Only a reply to an answered request has a start we know.
                if (cancelled || left || replies >= answered) return;
                var waited = clock.Elapsed - answeredAt;
                if (waited != options.WriteTimeout) problem ??= $"a blocked reply was abandoned after {waited}, not {options.WriteTimeout}";
            };
            var bytes = new List<byte>();
            int requests = random.Next(1, 4);
            for (int i = 0; i < requests; i++)
            {
                byte[] body = new byte[random.Next(3) == 0 ? 0 : random.Next(1, 24)];
                for (int j = 0; j < body.Length; j++) body[j] = (byte)('a' + (i * 7 + j) % 26);
                bodies.Add(body);
                string head = body.Length == 0 && random.Next(2) == 0
                    ? $"GET /{i} HTTP/1.1\r\nHost: x\r\n\r\n"
                    : $"POST /{i} HTTP/1.1\r\nHost: x\r\nContent-Length: {body.Length}\r\n\r\n";
                bytes.AddRange(Encoding.ASCII.GetBytes(head));
                bytes.AddRange(body);
                ends.Add(bytes.Count);
            }
            wire = [.. bytes];
        }

        Exception Fail(string what) =>
            new InvalidDataException($"seed {seed}: {what}\n  steps:{trace}\n  at {clock.Elapsed}, fed {sent} of {wire.Length}, " +
                $"invoked {invoked}, answered {answered}, wrote {peer.Written.Length} bytes");

        ValueTask<HttpResponse> Handle(HttpRequest request, CancellationToken token)
        {
            if (Environment.CurrentManagedThreadId != thread) throw Fail("the handler ran on another thread");
            if (handler is not null) throw Fail("two handlers at once");
            if (cancelled) throw Fail("a handler started after the host cancelled");
            int index = invoked++;
            if (request.Path != $"/{index}") throw Fail($"handler {index} got {request.Path}");
            if (sent < ends[index]) throw Fail($"handler {index} ran before its request was complete");
            if (!request.Body.Span.SequenceEqual(bodies[index])) throw Fail($"handler {index} got the wrong body");
            handlerIndex = index;
            var pending = handler = new TaskCompletionSource<HttpResponse>();
            handlerAt = clock.Elapsed;
            // A handler that honors cancellation, as the API asks. Unless the
            // host cancelled, the only reason is its own time limit.
            token.UnsafeRegister(_ =>
            {
                if (pending.Task.IsCompleted) return;
                var waited = clock.Elapsed - handlerAt;
                if (!cancelled && waited != options.HandlerTimeout)
                    problem ??= $"handler {index} was cancelled after {waited}, not {options.HandlerTimeout}";
                pending.TrySetCanceled(token);
            }, null);
            return new ValueTask<HttpResponse>(pending.Task);
        }

        void Settle()
        {
            Posted += context.Drain(random);
            if (problem is not null) throw Fail(problem);
            CheckOutput();
        }

        // Replies are complete, in order, and each 200 carries its own index.
        // Only the last reply may be an error or cut short.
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
                int length = 0;
                foreach (string line in head.Split("\r\n"))
                    if (line.StartsWith("Content-Length:", StringComparison.OrdinalIgnoreCase)) length = int.Parse(line[15..]);
                int next = at + headEnd + 4 + length;
                if (status != 200)
                {
                    if (next < written.Length) throw Fail($"bytes follow a {status} reply");
                    break;
                }
                if (next > written.Length) break;
                string body = Encoding.ASCII.GetString(written, at + headEnd + 4, length);
                if (body != good.ToString()) throw Fail($"reply {good} carries {body}");
                good++;
                at = next;
            }
            if (good > answered) throw Fail($"{good} replies for {answered} answers");
            replies = good;
        }

        void Step()
        {
            Steps++;
            var actions = new List<(string Name, Action Run)>();
            // Twice as likely as any other step, so most runs reach a handler.
            if (sent < wire.Length && !left)
                for (int twice = 0; twice < 2; twice++) actions.Add(("feed", () =>
                {
                    int size = random.Next(1, Math.Min(wire.Length - sent, 40) + 1);
                    sent += size;
                    peer.Feed(wire.AsSpan(sent - size, size));
                }));
            actions.Add(("wait", () => clock.Advance(TimeSpan.FromMilliseconds(random.Next(10) == 0 ? random.Next(40_000) : random.Next(800)))));
            if (handler is { } pending)
            {
                actions.Add(("answer", () =>
                {
                    handler = null;
                    answeredAt = clock.Elapsed;
                    if (pending.TrySetResult(new HttpResponse(200, Encoding.ASCII.GetBytes(handlerIndex.ToString())))) answered++;
                }));
                if (random.Next(8) == 0)
                    actions.Add(("throw", () =>
                    {
                        handler = null;
                        pending.TrySetException(new InvalidOperationException("handler failed"));
                    }));
            }
            if (random.Next(6) == 0) actions.Add(("hold", peer.HoldWrites));
            if (random.Next(4) == 0) actions.Add(("release", peer.ReleaseWrites));
            if (!left && random.Next(sent == wire.Length ? 3 : 15) == 0) actions.Add(("leave", () => { left = true; peer.End(); }));
            if (!cancelled && random.Next(25) == 0) actions.Add(("cancel", () => { cancelled = true; host.Cancel(); }));
            var (name, run) = actions[random.Next(actions.Count)];
            trace.Append(' ').Append(name);
            run();
            // A handler that was cancelled or timed out is no longer ours to answer.
            if (handler is { Task.IsCompleted: true }) handler = null;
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
                int steps = random.Next(1, 40);
                for (int i = 0; i < steps && !serving.IsCompleted; i++) Step();
                // Whatever state we stopped in, no connection may outlive its
                // deadlines. The client says nothing more and time passes.
                trace.Append(" |");
                for (int i = 0; i < 12 && !serving.IsCompleted; i++)
                {
                    clock.Advance(TimeSpan.FromSeconds(31));
                    if (handler is { Task.IsCompleted: true }) handler = null;
                    Settle();
                }
                if (!serving.IsCompleted) throw Fail("the connection is still open six minutes after the last event");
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
        long steps = 0, posted = 0, invoked = 0, answered = 0, cancelled = 0, faulted = 0;
        for (int seed = 0; seed < seeds; seed++)
        {
            var scenario = new Scenario(seed);
            scenario.Run();
            steps += scenario.Steps;
            posted += scenario.Posted;
            invoked += scenario.Invoked;
            answered += scenario.Answered;
            if (scenario.Cancelled) cancelled++;
            if (scenario.Faulted) faulted++;
        }
        if (invoked < seeds * 3 / 4 || answered < seeds / 2) throw new InvalidDataException($"only {invoked} handler calls and {answered} answers in {seeds} runs");
        Console.WriteLine($"Scheduled {seeds} seeded connections on one thread: {steps} steps, {posted} posted continuations, " +
            $"{invoked} handler calls, {answered} answers, {cancelled} host cancels, {faulted} ended by exception, " +
            $"in {Stopwatch.GetElapsedTime(start).TotalSeconds:F1} s");
    }
}
