#nullable enable
using System.Text;
using System.Text.RegularExpressions;
using Http11;

namespace Simulation;

// RFC 9110 §10.1.1 and RFC 9112 §9.2. A grant permits the upload. A hint
// leaves the same request outstanding. Neither may dispatch the queued GET.
static class InterimScheduleChecks
{
    const string Grant = "HTTP/1.1 100 Continue\r\n\r\n";
    const string Next = "GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n";
    const string First = "HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabc";
    const string Last = "HTTP/1.1 204 \r\nConnection: close\r\n\r\n";
    const string Refusal = "HTTP/1.1 500 \r\nConnection: close\r\nContent-Length: 0\r\n\r\n";

    sealed class Coverage
    {
        internal int Grants, Callbacks, Coalesced, Successors, Exhausted, TimedOut;
    }

    static void Run(int seed, ScheduleContext context, Coverage seen)
    {
        var random = new Random(seed);
        var clock = new ManualClock();
        using var peer = new ScriptedStream();
        var options = new ServerOptions { TimeProvider = clock, MaxInterim = random.Next(1, 4), Metrics = new() };
        bool expect = random.Next(2) == 0;
        bool chunked = random.Next(2) == 0;
        int proposals = random.Next(1, 4);
        int allowed = options.MaxInterim - (expect ? 1 : 0);
        int calls = 0, callbacks = 0;
        string prefix = expect ? Grant : "";
        string? problem = null;
        TaskCompletionSource<HttpResponse>? pending = null;

        // Only the Date field uses wall time. Everything else, including
        // the precise location of each Link and the final body, must match.
        string Output() => Regex.Replace(Encoding.ASCII.GetString(peer.Written), @"Date: [^\r\n]{29}\r\n", "");
        void Require(bool ok, string why)
        {
            if (!ok || problem != null)
                throw new InvalidDataException($"interim seed {seed}: {problem ?? why}, calls {calls}, callbacks {callbacks}, output {Output()}");
        }

        HttpResponse Hint(int index) => HttpResponse.EarlyHints($"</{index}>", _ =>
        {
            if (Output() != prefix || peer.Flushes != index + 1 + (expect ? 1 : 0) || callbacks++ != index || calls != 1)
                problem ??= "wrong 103 sequence";
            pending = new();
            return new(pending.Task);
        });

        var serving = HttpServer.ServeConnectionAsync(peer, options, (request, _) =>
        {
            if (++calls == 1)
            {
                if (request.Target != "/post" || !request.Body.Span.SequenceEqual("abc"u8))
                    problem ??= "wrong uploaded bytes";
                return ValueTask.FromResult(Hint(0));
            }
            if (calls != 2 || request.Target != "/next" || !request.Body.IsEmpty || Output() != prefix + First)
                problem ??= "pipeline successor dispatched out of order";
            return ValueTask.FromResult(new HttpResponse(204));
        });

        void Feed(string bytes)
        {
            peer.Feed(Encoding.ASCII.GetBytes(bytes));
            context.Drain(random);
        }

        string head = "POST /post HTTP/1.1\r\nHost: x\r\n" + (expect ? "Expect: 100-continue\r\n" : "") +
            (chunked ? "Transfer-Encoding: chunked\r\n\r\n" : "Content-Length: 3\r\n\r\n");
        string body = chunked ? "2\r\nab\r\n1\r\nc\r\n0\r\n\r\n" : "abc";
        if (expect)
        {
            int cut = random.Next(1, head.Length);
            Feed(head[..cut]);
            Require(Output() == "" && calls == 0, "missing or premature 100");
            peer.HoldWrites();
            Feed(head[cut..]);
            clock.Advance(TimeSpan.FromMilliseconds(random.Next(100)));
            Require(Output() == "" && calls == 0, "dispatch before 100");
            peer.ReleaseWrites();
            context.Drain(random);
            Require(Output() == Grant && peer.Flushes == 1 && calls == 0, "missing or premature 100");
            seen.Grants++;
            int split = random.Next(body.Length);
            Feed(body[..split]);
            Require(Output() == Grant && calls == 0, "dispatch before complete upload");
            body = body[split..];
        }

        // Either one write contains both requests, or the last upload byte
        // and the entire successor share one read after the client sees 100.
        peer.HoldWrites();
        Feed((expect ? "" : head) + body + Next);
        Require(calls == 1 && callbacks == 0 && Output() == prefix, "wrong 103 sequence");
        if (!expect)
        {
            Require(peer.Reads == 1, "pipeline needed another read");
            seen.Coalesced++;
        }

        for (int i = 0; i < Math.Min(allowed, proposals); i++)
        {
            if (random.Next(5) == 0)
            {
                clock.Advance(options.WriteTimeout);
                context.Drain(random);
                peer.ReleaseWrites();
                context.Drain(random);
                Require(serving.IsCanceled && calls == 1 && callbacks == i && Output() == prefix &&
                    options.Metrics[ExchangeOutcome.ResponseTimeout] == 1, "late 103 or successor after timeout");
                seen.TimedOut++;
                return;
            }
            prefix += $"HTTP/1.1 103 Early Hints\r\nLink: </{i}>\r\n\r\n";
            peer.ReleaseWrites();
            context.Drain(random);
            Require(Output() == prefix && callbacks == i + 1 && calls == 1 && pending != null, "wrong 103 sequence");
            seen.Callbacks++;
            clock.Advance(TimeSpan.FromMilliseconds(random.Next(100)));
            peer.HoldWrites();
            var callback = pending!;
            pending = null;
            callback.SetResult(i + 1 == proposals ? new HttpResponse(200, "abc"u8.ToArray()) : Hint(i + 1));
            context.Drain(random);
            Require(Output() == prefix && callbacks == i + 1 && calls == 1, "wrong 103 sequence");
        }

        peer.ReleaseWrites();
        context.Drain(random);
        if (proposals > allowed)
        {
            Require(serving.IsCompletedSuccessfully && calls == 1 && Output() == prefix + Refusal &&
                options.Metrics[ExchangeOutcome.ApplicationFailed] == 1, "wrong 103 sequence");
            seen.Exhausted++;
        }
        else
        {
            Require(serving.IsCompletedSuccessfully && calls == 2 && Output() == prefix + First + Last &&
                options.Metrics[ExchangeOutcome.Completed] == 2, "lost pipeline successor");
            seen.Successors++;
        }
    }

    internal static void Check(int count)
    {
        var previous = SynchronizationContext.Current;
        var seen = new Coverage();
        try
        {
            for (int seed = 0; seed < count; seed++)
            {
                var context = new ScheduleContext();
                SynchronizationContext.SetSynchronizationContext(context);
                Run(seed, context, seen);
            }
        }
        finally { SynchronizationContext.SetSynchronizationContext(previous); }
        string report = $"{count} interim schedules, {seen.Grants} grants, {seen.Callbacks} hint callbacks, " +
            $"{seen.Coalesced} single-write pipelines, {seen.Successors} successors, {seen.Exhausted} exhausted limits, {seen.TimedOut} stalled writes";
        if (count >= 500 && new[] { seen.Grants, seen.Callbacks, seen.Coalesced, seen.Successors, seen.Exhausted, seen.TimedOut }.Contains(0))
            throw new InvalidDataException(report);
        Console.WriteLine(report);
    }
}
