using System.Text;
using Http11;

static class Controlled
{
    const string Head = "POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 2\r\n\r\n";
    const string Next = "GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";
    static readonly TimeSpan Watchdog = TimeSpan.FromSeconds(10);
    enum Mode { Wait, HeadFault, FlushFault, EndFault, AbandonRead, AbandonFlush, Cancel, Body, Handler, Write }

    static void Check(bool condition, string detail)
    {
        if (!condition) throw new InvalidDataException(detail);
    }

    // Even a successful write can remain invisible until a flush. Withhold
    // the first byte until the head and the second until the response chunk.
    sealed class Peer(Mode mode) : TestConnection(Encoding.ASCII.GetBytes(Head + "ab" + Next))
    {
        int reads;
        public int Flushes;
        public readonly TaskCompletionSource Reading = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Writing = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public string Sent => Encoding.ASCII.GetString(output.WrittenSpan);
        public bool Hold => mode is Mode.Cancel or Mode.AbandonRead or Mode.AbandonFlush;

        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token)
        {
            switch (++reads)
            {
                case 1: return Read(buffer.Span[..Head.Length]);
                case 2:
                    Check(Flushes == 1 && Sent.EndsWith("\r\n\r\n"), "Read before head flush");
                    return Read(buffer.Span[..1]);
                case 3:
                    if (Hold && mode != Mode.AbandonFlush)
                    {
                        Reading.SetResult();
                        await Release.Task.WaitAsync(Watchdog);
                    }
                    else if (mode is Mode.Body or Mode.Handler or Mode.Write)
                        await Task.Delay(Timeout.Infinite, token);
                    else
                        Check(Flushes == 2 && Sent.EndsWith("1\r\na\r\n"), "Read before chunk flush");
                    break;
            }
            return Read(buffer.Span);
        }

        public override async Task FlushAsync(CancellationToken token)
        {
            switch (++Flushes)
            {
                case 1 when mode == Mode.HeadFault:
                case 2 when mode == Mode.FlushFault:
                case 3 when mode == Mode.EndFault:
                    throw new IOException("Controlled flush failure");
                case 2 when Hold && mode != Mode.AbandonRead:
                    Writing.SetResult();
                    // A transport may ignore cancellation while it owns the operation.
                    await Release.Task.WaitAsync(Watchdog);
                    break;
            }
        }
    }

    public static async Task RunAsync()
    {
        foreach (var mode in Enum.GetValues<Mode>())
            await Run(mode).WaitAsync(Watchdog);
        await Refused();
        Console.WriteLine("Duplex transport passed flush barriers, failures, joins, deadlines and invalid combinations");
    }

    static async Task Run(Mode mode)
    {
        using var peer = new Peer(mode);
        using var stop = new CancellationTokenSource();
        var metrics = new ServerMetrics();
        var settings = new ServerOptions { Metrics = metrics };
        var shortLimit = TimeSpan.FromMilliseconds(250);
        settings = mode switch
        {
            Mode.Body => settings with { BodyTimeout = shortLimit },
            Mode.Handler => settings with { HandlerTimeout = shortLimit },
            Mode.Write => settings with { WriteTimeout = shortLimit },
            _ => settings
        };
        int calls = 0;
        HttpRequestBody? reader = null;
        HttpResponseBody? writer = null;
        var cancelled = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);

        async ValueTask Produce(HttpRequestBody input, HttpResponseBody output, CancellationToken token)
        {
            reader = input;
            writer = output;
            var bytes = new byte[1];
            Check(await input.ReadAsync(bytes) == 1 && bytes[0] == 'a', "Missing a");
            await output.WriteAsync(bytes);
            if (peer.Hold)
            {
                token.Register(() => cancelled.TrySetResult());
                if (mode == Mode.AbandonRead) { _ = input.ReadAsync(bytes); return; }
                if (mode == Mode.AbandonFlush) { _ = output.FlushAsync(); return; }
                await Task.WhenAll(input.ReadAsync(bytes).AsTask(), output.FlushAsync().AsTask());
                return;
            }

            try { await output.FlushAsync(); }
            catch (IOException) when (mode == Mode.FlushFault) { }
            await input.DrainAsync();
        }

        var session = HttpServer.ServeConnectionAsync(peer, settings, (request, _, _) =>
            ValueTask.FromResult(++calls == 1 ? HttpResponse.Duplex(Produce) : new HttpResponse(204)), stop.Token);
        if (peer.Hold)
        {
            if (mode != Mode.AbandonFlush) await peer.Reading.Task.WaitAsync(Watchdog);
            if (mode != Mode.AbandonRead) await peer.Writing.Task.WaitAsync(Watchdog);
            if (mode == Mode.Cancel) stop.Cancel();
            await cancelled.Task.WaitAsync(Watchdog);
            Check(!session.IsCompleted, $"{mode} released the connection before joining");
            peer.Release.SetResult();
        }
        var expected = mode switch
        {
            Mode.Wait => ExchangeOutcome.Completed,
            Mode.AbandonRead or Mode.AbandonFlush => ExchangeOutcome.ApplicationFailed,
            Mode.Cancel => ExchangeOutcome.Cancelled,
            Mode.Body => ExchangeOutcome.BodyTimeout,
            Mode.Handler => ExchangeOutcome.HandlerTimeout,
            Mode.Write => ExchangeOutcome.ResponseTimeout,
            _ => ExchangeOutcome.TransportFailed
        };
        try { await session; }
        catch (IOException) when (expected == ExchangeOutcome.TransportFailed) { }
        catch (OperationCanceledException) when (expected != ExchangeOutcome.Completed) { }

        Check(calls == (mode == Mode.Wait ? 2 : 1), $"{mode} successor count");
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
            Check(metrics[outcome] == (outcome == expected ? calls : 0), $"{mode} wrong {outcome} count");
        Check(peer.Sent.StartsWith("HTTP/1.1 200 OK\r\n"), $"{mode} missing head");
        string tail = peer.Sent.Split("\r\n\r\n", 2)[1];
        Check(mode switch
        {
            Mode.HeadFault => tail == "" && reader == null,
            Mode.Wait => tail.StartsWith("1\r\na\r\n0\r\n\r\nHTTP/1.1 204 ") && peer.Flushes == 3,
            Mode.EndFault => tail == "1\r\na\r\n0\r\n\r\n",
            _ => tail == "1\r\na\r\n"
        }, $"{mode} unexpected suffix {tail}");
        if (reader != null)
        {
            try { await reader.DrainAsync(); throw new InvalidDataException("Reader remained live"); }
            catch (ObjectDisposedException) { }
            try { await writer!.FlushAsync(); throw new InvalidDataException("Writer remained live"); }
            catch (ObjectDisposedException) { }
        }
    }

    static async Task Refused()
    {
        int started = 0;
        var response = HttpResponse.Duplex((_, _, _) => { started++; return default; });
        foreach (var mode in new[] { "buffered", "HEAD", "body", "hints" })
        {
            using var peer = new TestPeer(mode == "HEAD" ? Head.Replace("POST", "HEAD") : Head);
            if (mode == "buffered")
                await HttpServer.ServeConnectionAsync(peer, new(), (_, _) => ValueTask.FromResult(response));
            else
                await HttpServer.ServeConnectionAsync(peer, new(), (_, _, _) => ValueTask.FromResult(mode switch
                {
                    "body" => response with { Body = "x"u8.ToArray() },
                    "hints" => HttpResponse.EarlyHints("</x>", _ => ValueTask.FromResult(response)),
                    _ => response
                }));
            Check(started == 0 && peer.Sent.Contains("HTTP/1.1 500 ") && peer.Sent.Contains("Connection: close")
                && !peer.Sent.Contains("200 OK"), $"{mode} accepted a duplex response");
        }
    }

    sealed class TestPeer(string head) : TestConnection(Encoding.ASCII.GetBytes(head + "ab"))
    {
        public string Sent => Encoding.ASCII.GetString(output.WrittenSpan);
    }
}
