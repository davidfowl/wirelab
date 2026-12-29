using Http11;
using System.Net;
using System.Net.Sockets;

/// <summary>Drives one pool from standard input, for the test shared by the three libraries.</summary>
static class PoolProbe
{
    public static async Task Run(int port, int max, int idleMs, int waitMs, string[] stream)
    {
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        // "tls ROOTS" and "tunnel ROOTS" come last. A tunnel starts with CONNECT to the same port.
        bool tunnel = stream is [.., "tunnel", _];
        var tls = tunnel || stream is [.., "tls", _] ? new ClientTls("origin.test", TlsProbe.Trust(File.ReadAllText(stream[^1]))) : null;
        if (tls != null) stream = stream[..^2];
        await using var pool = new ClientPool($"127.0.0.1:{port}", async cancellation =>
        {
            var socket = new Socket(SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
            try { await socket.ConnectAsync(IPAddress.Loopback, port, cancellation); }
            catch { socket.Dispose(); throw; }
            Stream transport = stream switch
            {
                ["held"] => new HeldStream(socket, release.Task),
                ["wrapped"] => new BufferedStream(new NetworkStream(socket, ownsSocket: true)),
                _ => new NetworkStream(socket, ownsSocket: true)
            };
            if (tunnel) transport = (await new ClientConnection(transport, "proxy.test").OpenTunnelToAsync("origin.test:443", cancellation)).Stream;
            return tls == null ? transport : await tls.OverAsync(transport, cancellation);
        }, new()
        {
            MaxConnections = max,
            ConnectTimeout = TimeSpan.FromSeconds(5),
            IdleTimeout = TimeSpan.FromMilliseconds(idleMs),
            WaitTimeout = TimeSpan.FromMilliseconds(waitMs),
            SendIdempotentAgain = stream is ["again"],
            Connection = new() { ExchangeTimeout = TimeSpan.FromSeconds(2) }
        });
        using var input = new StreamReader(Console.OpenStandardInput());
        var running = new List<Task>();
        // Each call takes its turn at the pool before it first awaits, so the
        // pool sees the lines in order.
        while (await input.ReadLineAsync() is { } line)
            running.Add(line.Split(' ') switch
            {
                ["send", var path] => Send(pool, Request(path)),
                ["post", var path] => Send(pool, new(path.StartsWith("/put") ? "PUT" : "POST", path, "ok"u8.ToArray())),
                ["cancel", var path] => Cancel(pool, Request(path)),
                ["open", var path] => Forget(pool, Request(path)),
                ["close"] => Close(pool),
                ["release"] => Task.Run(release.SetResult),
                _ => throw new InvalidDataException(line)
            });
        await Task.WhenAll(running);
    }

    // The path names the request, for tests/library/client_interrupt.py.
    static ClientRequest Request(string path) =>
        path.StartsWith("/big") ? new("POST", path, new byte[4 << 20]) :
        path.StartsWith("/up") || path.StartsWith("/badsource") ? new(path.StartsWith("/upput") ? "PUT" : "POST", path) { Upload = Source(path) } :
        path.StartsWith("/expect") ? new("POST", path, "ok"u8.ToArray()) { ExpectContinue = true } :
        new("GET", path);

    static async Task Send(ClientPool pool, ClientRequest request, CancellationToken cancellation = default)
    {
        string outcome;
        var content = new Content(request.Target);
        try
        {
            if (request.Target.StartsWith("/down") || request.Target.StartsWith("/badsink"))
                outcome = $"{(await pool.DownloadAsync(request, content, cancellation)).StatusCode} {content.Seen}";
            else outcome = (await pool.SendAsync(request, cancellation)).StatusCode.ToString();
        }
        catch (Exception error) when (error is IClientFailure)
        {
            // The word failed stands for "may have been sent".
            var failure = (IClientFailure)error;
            if (error is OperationCanceledException != (failure.Reason == ClientFailureReason.Canceled)) throw;
            outcome = (failure.MayHaveBeenSent ? "failed " : "") + failure.Reason switch
            {
                ClientFailureReason.PoolFull => "full",
                ClientFailureReason.PoolClosed => "refused",
                ClientFailureReason.Refused => "invalid",
                ClientFailureReason.Canceled => "cancelled",
                var other => other.ToString().ToLowerInvariant()
            };
        }
        Console.WriteLine($"{request.Target} {outcome}");
    }

    // Open a reply and neither copy nor dispose it.
    static async Task Forget(ClientPool pool, ClientRequest request)
    {
        var reply = await pool.OpenAsync(request);
        Console.WriteLine($"{request.Target} opened {reply.StatusCode}");
    }

    static async Task Cancel(ClientPool pool, ClientRequest request)
    {
        using var source = new CancellationTokenSource(TimeSpan.FromMilliseconds(500));
        await Send(pool, request, source.Token);
    }

    static ClientUpload Source(string path)
    {
        var content = new Content(path);
        return new(content, path.StartsWith("/upfixed") ? content.Size : null)
        {
            Trailers = path.StartsWith("/uptrail") ? new(["X-Count"], _ => new([new("X-Count", content.Size.ToString())])) : null,
        };
    }

    // Counting bytes: a source of as many as the path says after a dash, or a destination that
    // checks them. The bad ones fail after 1,000.
    sealed class Content(string path) : MemoryStream
    {
        readonly int size = path.IndexOf('-') is var dash and > 0 ? int.Parse(path[(dash + 1)..]) : 100_000;
        int at;
        public int Size => size;
        bool changed;
        public string Seen => changed ? "changed" : at.ToString();

        void Check()
        {
            if (path.StartsWith("/bad") && at >= 1000) throw new IOException("As the test asked");
        }

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellation = default)
        {
            Check();
            int count = Math.Min(buffer.Length, size - at);
            foreach (ref byte b in buffer.Span[..count]) b = (byte)(at++ % 251);
            return new(count);
        }

        public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken cancellation = default)
        {
            foreach (byte b in buffer.Span) changed |= b != at++ % 251;
            Check();
            return default;
        }
    }

    // Says that it is closing, and stays open until the test lets it.
    sealed class HeldStream(Socket socket, Task release) : NetworkStream(socket, ownsSocket: true)
    {
        public override async ValueTask DisposeAsync()
        {
            if (!release.IsCompleted) Console.WriteLine("closing");
            await release;
            await base.DisposeAsync();
        }
    }

    static async Task Close(ClientPool pool)
    {
        await pool.DisposeAsync();
        Console.WriteLine("closed");
    }
}
