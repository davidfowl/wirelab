using Http11;
using System.Net.Sockets;

/// <summary>One exchange with more content than fits in memory, for tests/library/client_large.py.</summary>
static class LargeProbe
{
    // Counts what it gets, or gives so many bytes.
    sealed class Counter(long left, int width = int.MaxValue) : Stream
    {
        internal long Count;
        public override bool CanRead => true;
        public override bool CanWrite => true;
        public override bool CanSeek => false;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken cancellation = default)
        {
            Count += bytes.Length;
            return default;
        }
        public override ValueTask<int> ReadAsync(Memory<byte> bytes, CancellationToken cancellation = default)
        {
            int count = (int)Math.Min(left, Math.Min(width, bytes.Length));
            bytes.Span[..count].Fill((byte)'x');
            left -= count;
            return new(count);
        }
        public override void Flush() { }
        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
    }

    public static async Task Run(int port, string order, long size, long requestLimit, long responseLimit)
    {
        using var socket = new TcpClient("127.0.0.1", port) { NoDelay = true };
        var sink = new Counter(0);
        string status = "failed";
        try
        {
            await using var client = new ClientConnection(socket.GetStream(), $"127.0.0.1:{port}", new()
            {
                ExchangeTimeout = TimeSpan.FromSeconds(100),
                MaxRequestBodyBytes = requestLimit, MaxResponseBodyBytes = responseLimit
            });
            var request = order switch
            {
                "down" or "kept" => new ClientRequest("GET", "/"),
                "body" => new("POST", "/", new byte[size]),
                _ => new("POST", "/") { Upload = new(new Counter(size, order == "bytes" ? 1 : int.MaxValue), order == "up" ? size : null) }
            };
            var reply = order == "kept" ? await client.SendAsync(request) : await client.DownloadAsync(request, sink);
            if (order == "kept") sink.Count = reply.Body.Length;
            status = reply.StatusCode.ToString();
        }
        catch (Exception e) when (e is IOException or InvalidDataException or ArgumentException or OperationCanceledException) { }
        Console.WriteLine($"{status} {sink.Count}");
        Console.ReadLine(); // The test looks at our memory first.
    }
}
