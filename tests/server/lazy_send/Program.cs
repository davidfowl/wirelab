using System.Net;
using System.Net.Sockets;

// #296. The timeout is a test safeguard. Marks record observations in
// program order, with 1 if a writer exists and 0 otherwise.
bool eager = args switch
{
    ["eager"] => true,
    ["lazy"] => false,
    _ => throw new ArgumentException("expected eager or lazy")
};
using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(30));
var token = limit.Token;
using var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var source = new byte[4 << 20];
new Random(296).NextBytes(source);
var scratch = new byte[16384];

async Task Check(NetworkStream reader, ReadOnlyMemory<byte> expected)
{
    while (!expected.IsEmpty)
    {
        int n = Math.Min(expected.Length, scratch.Length);
        await reader.ReadExactlyAsync(scratch.AsMemory(0, n), token);
        if (!scratch.AsSpan(0, n).SequenceEqual(expected.Span[..n]))
            throw new InvalidDataException("wrong bytes");
        expected = expected[n..];
    }
}

async Task Cancelled(ValueTask send, CancellationToken stopped)
{
    try { await send.AsTask().WaitAsync(token); }
    catch (OperationCanceledException ex) when (ex.CancellationToken == stopped) { return; }
    throw new InvalidOperationException("write ignored cancellation");
}

foreach (var path in new[] { "direct", "retry", "pair" })
{
    using var peer = new TcpClient { ReceiveBufferSize = 8192 };
    await peer.ConnectAsync((IPEndPoint)listener.LocalEndpoint, token);
    using var socket = await listener.AcceptSocketAsync(token);
    socket.SendBufferSize = 8192;
    socket.NoDelay = true;
    using var stream = SocketWatch.TryOpen(socket) ?? throw new Exception("expected Linux watcher");
    var reader = peer.GetStream();
    var marks = new List<string> { path };
    WatchedStream.WriteSide? writer = null;
    void Mark(string name, bool needed = true)
    {
        var side = stream.Writer;
        if ((side != null) != (needed || eager) || writer != null && writer != side)
            throw new InvalidOperationException($"unexpected writer at {path}/{name}");
        writer = side;
        marks.Add($"{name}({(side == null ? 0 : 1)})");
    }

    Mark("born", false);
    var tag = source.AsMemory(37, 11);
    if (path == "direct")
    {
        var stopped = new CancellationToken(canceled: true);
        await Cancelled(stream.WriteAsync(tag, stopped), stopped);
        Mark("precancel", false);
        foreach (int length in new[] { 0, 7, 83 })
        {
            var part = source.AsMemory(29, length);
            var send = stream.WriteAsync(part, token);
            if (!send.IsCompletedSuccessfully) throw new Exception("expected synchronous write");
            await send;
            await Check(reader, part);
        }
        Mark("fast", false);
        var large = source.AsMemory(137);
        var pending = stream.WriteAsync(large, token);
        if (pending.IsCompleted) throw new Exception("expected backpressure");
        Mark("blocked");
        await Check(reader, large);
        await pending.AsTask().WaitAsync(token);
        Mark("checked");
        await stream.WriteAsync(tag, token);
        await Check(reader, tag);
        Mark("reused");
    }
    else if (path == "retry")
    {
        // Fill the socket before its first watched send. The one-byte
        // write either completes or has no transmitted prefix to retry.
        int filled = 0;
        while (true)
        {
            token.ThrowIfCancellationRequested();
            int n = socket.Send(source.AsSpan(filled), SocketFlags.None, out var error);
            if (error == SocketError.WouldBlock) break;
            if (error != SocketError.Success || n <= 0) throw new Exception("expected full socket");
            filled += n;
        }
        using var stop = new CancellationTokenSource();
        var pending = stream.WriteAsync(tag[..1], stop.Token);
        if (filled == 0 || pending.IsCompleted) throw new Exception("expected first write to wait");
        Mark("blocked");
        stop.Cancel();
        await Cancelled(pending, stop.Token);
        Mark("cancelled");
        var retry = stream.WriteAsync(tag, token);
        Mark("retried");
        await Check(reader, source.AsMemory(0, filled));
        await Check(reader, tag);
        await retry.AsTask().WaitAsync(token);
        Mark("checked");
    }
    else
    {
        var second = source.AsMemory(911, 123);
        var both = stream.WriteAsync(tag, second, token);
        Mark("submitted");
        await both.AsTask().WaitAsync(token);
        await Check(reader, tag);
        await Check(reader, second);
        Mark("checked");
    }
    socket.Shutdown(SocketShutdown.Send);
    if (await reader.ReadAsync(scratch, token) != 0) throw new Exception("unexpected trailing bytes");
    Mark("eof");
    Console.WriteLine(string.Join(" ", marks));
}
