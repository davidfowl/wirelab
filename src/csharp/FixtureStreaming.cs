using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

sealed partial class FixtureApplication
{
    public override async ValueTask<Stream> OpenBodyStreamAsync(Wire wire, RequestHead head)
    {
        await wire.Write(Wire.Start(200, head.Close) + "Transfer-Encoding: chunked\r\n\r\n");
        return new ChunkedEcho(wire);
    }

    public override Task HandoffAsync(Wire wire, Stream transport) => wire.Opaque(transport);

    // Emit only payload chunks here. The terminal chunk is sent by RespondAsync
    // after the complete request, including its trailer section, has arrived.
    sealed class ChunkedEcho(Wire wire) : Stream
    {
        public override async ValueTask WriteAsync(ReadOnlyMemory<byte> bytes, CancellationToken token = default)
        {
            token.ThrowIfCancellationRequested();
            if (bytes.IsEmpty) return;
            await wire.Write($"{bytes.Length:x}\r\n");
            await wire.WriteBytes(bytes);
            await wire.Write("\r\n");
        }

        public override Task FlushAsync(CancellationToken token) => Task.CompletedTask;
        public override void Flush() { }
        public override bool CanRead => false;
        public override bool CanSeek => false;
        public override bool CanWrite => true;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
    }
}
