#nullable enable
using System.Text;
using Http11;

namespace Simulation;

// Launch a request read and a reply write together. The seed chooses whether
// the blocked write resumes before or after each fragment of the upload.
// A successful last chunk authorizes reuse only after both halves finish.
static class DuplexScheduleChecks
{
    enum Ending { Complete, Eof, Unread, BodyDeadline, WriteDeadline }
    const string Next = "GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n";
    const string First = "1\r\na\r\n";
    const string Echo = First + "1\r\nb\r\n";

    static (Ending End, bool Chunked, bool ReadFirst) Run(int seed)
    {
        var random = new Random(seed);
        var end = (Ending)random.Next(Enum.GetValues<Ending>().Length);
        bool chunked = random.Next(2) == 0;
        var context = new ScheduleContext();
        var clock = new ManualClock { HoldTimers = true };
        using var peer = new ScriptedStream();
        var options = new ServerOptions
        {
            TimeProvider = clock, Metrics = new(),
            BodyTimeout = TimeSpan.FromSeconds(3),
            WriteTimeout = TimeSpan.FromSeconds(end == Ending.WriteDeadline ? 1 : 5)
        };
        var finish = new TaskCompletionSource();
        int calls = 0;
        bool complete = false, returned = false, overlapped = false, readFirst = false;
        string? problem = null;
        InvalidDataException Fail(string message) =>
            new($"seed {seed}, duplex {end}, chunked={chunked} at {clock.Elapsed}: {message}");

        async ValueTask<HttpResponse> Handle(HttpRequest request, HttpRequestBody body, CancellationToken token)
        {
            if (++calls > 1)
            {
                if (!returned || !complete || request.Path != "/next") problem = "unexpected successor";
                return new HttpResponse(204);
            }
            var prefix = new byte[1];
            if (await body.ReadAsync(prefix) != 1 || prefix[0] != 'a') problem = "missing first byte";
            return HttpResponse.Duplex(async (input, output, _) =>
            {
                var suffix = new byte[1];
                var read = end == Ending.Unread ? default : input.ReadAsync(suffix);
                peer.HoldWrites();
                var write = output.WriteAsync(prefix);
                overlapped = !write.IsCompleted && !read.IsCompleted;
                await write;
                readFirst = read.IsCompleted;
                await output.FlushAsync();
                if (end == Ending.Unread) return;
                if (await read != 1 || suffix[0] != 'b') problem = "missing second byte";
                await input.DrainAsync();
                if (!input.IsComplete || input.Trailers.Count != (chunked ? 1 : 0)) problem = "wrong upload end";
                complete = true;
                await output.WriteAsync(suffix);
                await finish.Task;
                returned = true;
            });
        }

        // RFC 9112 §§7.1, 8 and 9.3. No second status or zero chunk
        // after an incomplete upload, even if the producer returned normally.
        string Observe()
        {
            context.Drain(random);
            var parts = Encoding.ASCII.GetString(peer.Written).Split("\r\n\r\n", 2);
            if (parts.Length != 2 || !parts[0].StartsWith("HTTP/1.1 200 OK\r\n") ||
                !parts[0].EndsWith("\r\nTransfer-Encoding: chunked")) throw Fail("missing duplex head");
            if (end != Ending.Complete || !complete || !returned)
            {
                if (!Echo.StartsWith(parts[1], StringComparison.Ordinal) || calls > 1)
                    throw Fail("duplex terminal before upload completion");
            }
            if (problem != null) throw Fail(problem);
            return parts[1];
        }

        var previous = SynchronizationContext.Current;
        SynchronizationContext.SetSynchronizationContext(context);
        try
        {
            var serving = HttpServer.ServeConnectionAsync(peer, options, Handle);
            string fields = chunked ? "Transfer-Encoding: chunked\r\nTrailer: X-End" : "Content-Length: 2";
            peer.Feed(Encoding.ASCII.GetBytes($"POST / HTTP/1.1\r\nHost: x\r\n{fields}\r\n\r\n"));
            context.Drain(random);
            // Consume some of the original body deadline before entering duplex mode.
            var spent = TimeSpan.FromMilliseconds(random.Next(1, 500));
            clock.Advance(spent);
            peer.Feed(chunked ? "1\r\na\r\n"u8 : "a"u8);
            if (Observe() != "" || peer.Flushes != 1) throw Fail("expected only the flushed head");
            if (end != Ending.Unread && !overlapped) throw Fail("expected overlapping I/O");

            string rest = chunked ? "1\r\nb\r\n0\r\nX-End: yes\r\n\r\n" : "b";
            // Cut through the trailer terminator or through the payload.
            int cut = end == Ending.Eof ? random.Next(rest.Length) : rest.Length;
            int release = random.Next(cut + 1);
            byte[] bytes = Encoding.ASCII.GetBytes(rest[..cut] + (end == Ending.Eof ? "" : Next));
            for (int at = 0; at < bytes.Length;)
            {
                if (at == release)
                {
                    peer.ReleaseWrites();
                    Observe();
                }
                int limit = at < release ? release : bytes.Length;
                int size = random.Next(1, limit - at + 1);
                peer.Feed(bytes.AsSpan(at, size));
                at += size;
                Observe();
                if (complete && at < rest.Length) throw Fail("upload ended before its last byte");
            }
            if (release == bytes.Length)
            {
                peer.ReleaseWrites();
                Observe();
            }
            peer.End();
            Observe();

            if (end is Ending.BodyDeadline or Ending.WriteDeadline)
                clock.Advance(end == Ending.BodyDeadline ? options.BodyTimeout - spent : options.WriteTimeout);
            finish.SetResult();
            string tail = Observe();
            if (!serving.IsCompleted) throw Fail("duplex connection did not finish");
            if (end == Ending.Complete)
            {
                if (!serving.IsCompletedSuccessfully || !returned || calls != 2 ||
                    !tail.StartsWith(Echo + "0\r\n\r\nHTTP/1.1 204 \r\nDate: ") ||
                    !tail.EndsWith("\r\nConnection: close\r\n\r\n")) throw Fail("missing terminal or successor");
            }
            else if (calls != 1 || tail != (end is Ending.Eof or Ending.Unread ? First : Echo))
                throw Fail("unexpected bytes after incomplete exchange");

            if (peer.Flushes != (end == Ending.Complete ? 3 : 2)) throw Fail("wrong duplex flush count");
            var expected = end switch
            {
                Ending.Complete => ExchangeOutcome.Completed,
                Ending.Eof => ExchangeOutcome.Rejected,
                Ending.Unread => ExchangeOutcome.ApplicationFailed,
                Ending.BodyDeadline => ExchangeOutcome.BodyTimeout,
                _ => ExchangeOutcome.ResponseTimeout
            };
            foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
                if (options.Metrics[outcome] != (outcome == expected ? calls : 0)) throw Fail($"wrong {outcome} count");
            return (end, chunked, readFirst);
        }
        finally { SynchronizationContext.SetSynchronizationContext(previous); }
    }

    internal static void Check(int count)
    {
        int[,] paths = new int[Enum.GetValues<Ending>().Length, 2];
        int readFirst = 0, writeFirst = 0;
        for (int seed = 0; seed < count; seed++)
        {
            var (end, chunked, read) = Run(seed);
            paths[(int)end, chunked ? 1 : 0]++;
            if (end == Ending.Complete)
            {
                if (read) readFirst++;
                else writeFirst++;
            }
        }
        if (count >= 500 && (paths.Cast<int>().Any(n => n == 0) || readFirst == 0 || writeFirst == 0))
            throw new InvalidDataException($"duplex seeds 0..{count - 1} missed a path");
        Console.WriteLine($"Duplex {count} seeds (fixed/chunked): " + string.Join(", ",
            Enum.GetValues<Ending>().Select(e => $"{e} {paths[(int)e, 0]}/{paths[(int)e, 1]}")) +
            $", complete read first {readFirst}, write first {writeFirst}");
    }
}
