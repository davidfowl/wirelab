using System;
using System.Buffers;
using System.Buffers.Text;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Http11;

sealed partial class Wire
{
    // RFC 9112 §§6.3 and 7.1. A fixed upload borrows exactly a prefix.
    // Chunked completion needs an actual EOF, even at the configured limit.
    static int SourceWindow(bool chunked, int remaining, int capacity) =>
        chunked && remaining == 0 ? 1 : remaining < capacity ? remaining : capacity;

    async Task WriteSourceAsync(ClientUpload upload, int limit, bool expect,
        CancellationTokenSource exchange, CancellationToken cancellation)
    {
        bool chunked = upload.Length == null;
        int remaining = upload.Length ?? limit;
        const int block = Limits.ReadBufferBytes;
        // Reserve room for eight hex digits and CRLF. Right-align the
        // size in the gap so the payload stays in place for a single write.
        const int prefix = 8 + 2;
        const int capacity = block - prefix - 2;
        int overhead = Limits.ChunkOverhead - "0\r\n\r\n"u8.Length;
        var storage = ArrayPool<byte>.Shared.Rent(block);
        try
        {
            while (true)
            {
                cancellation.ThrowIfCancellationRequested();
                int window = SourceWindow(chunked, remaining, chunked ? capacity : block);
                if (window == 0) break;
                var data = storage.AsMemory(chunked ? prefix : 0, window);
                int count = await upload.Source.ReadAsync(data, cancellation);
                // Even an uncooperative source can finish after a refusal.
                // Join it, but never send its late bytes or a final chunk.
                cancellation.ThrowIfCancellationRequested();
                if ((uint)count > (uint)window || count > remaining)
                    throw new InvalidDataException("Upload exceeds the request budget or read window");
                if (count == 0)
                {
                    if (!chunked) throw new EndOfStreamException("Upload ended before Content-Length");
                    if (expect && remaining == limit)
                        throw new InvalidDataException("100-continue requires nonempty content");
                    output.Reset();
                    output.Append("0\r\n\r\n"u8);
                    await transport.WriteAsync(output.Written, cancellation);
                    break;
                }
                ReadOnlyMemory<byte> frame = data[..count];
                if (chunked)
                {
                    // Bound tiny-chunk overhead like the receiving pump.
                    // RFC 9112 §7.1.1 and the accounting study in evidence/METADATA.md.
                    frame = FrameChunk(storage, count);
                    overhead -= frame.Length - count;
                    if (overhead < 0) throw new InvalidDataException("Chunk overhead limit exceeded");
                }
                await transport.WriteAsync(frame, cancellation);
                remaining -= count;
                if (chunked || remaining != 0) await transport.FlushAsync(cancellation);
            }
            await transport.FlushAsync(cancellation);
        }
        catch
        {
            // A peer may wait forever for the missing suffix. Interrupt its
            // pending response read. A refusal already cancelled just this
            // writer and must still be allowed to deliver its response body.
            if (!cancellation.IsCancellationRequested) exchange.Cancel();
            throw;
        }
        finally
        {
            ArrayPool<byte>.Shared.Return(storage, clearArray: true);
        }

        static ReadOnlyMemory<byte> FrameChunk(byte[] bytes, int count)
        {
            if (!Utf8Formatter.TryFormat(count, bytes.AsSpan(0, prefix - 2), out int digits, 'x'))
                throw new InvalidDataException("Chunk size");
            int start = prefix - 2 - digits;
            bytes.AsSpan(0, digits).CopyTo(bytes.AsSpan(start));
            "\r\n"u8.CopyTo(bytes.AsSpan(prefix - 2));
            "\r\n"u8.CopyTo(bytes.AsSpan(prefix + count));
            return bytes.AsMemory(start, digits + count + 4);
        }
    }
}
