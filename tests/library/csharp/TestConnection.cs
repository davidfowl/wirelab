using System.Buffers;

// Deterministic duplex transport. Limit reads independently of the length of
// the supplied wire image and leave the response bytes available for checks.
class TestConnection(byte[] input, int readSize = int.MaxValue) : Stream
{
    protected readonly ArrayBufferWriter<byte> output = new(512);
    int cursor;

    protected void Reset()
    {
        cursor = 0;
        output.ResetWrittenCount();
    }

    public override bool CanRead => true;
    public override bool CanWrite => true;
    public override bool CanSeek => false;
    public override long Length => throw new NotSupportedException();
    public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
    public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
    public override void SetLength(long value) => throw new NotSupportedException();
    public override void Flush() { }
    public override int Read(byte[] buffer, int offset, int count) => Read(buffer.AsSpan(offset, count));
    public override void Write(byte[] buffer, int offset, int count) => output.Write(buffer.AsSpan(offset, count));

    public override int Read(Span<byte> buffer)
    {
        int count = Math.Min(input.Length - cursor, Math.Min(readSize, buffer.Length));
        input.AsSpan(cursor, count).CopyTo(buffer);
        cursor += count;
        return count;
    }

    public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        return new(Read(buffer.Span));
    }

    public override ValueTask WriteAsync(ReadOnlyMemory<byte> buffer, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        output.Write(buffer.Span);
        return ValueTask.CompletedTask;
    }
}
