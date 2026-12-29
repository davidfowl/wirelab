using System;
using System.Buffers;
using System.Buffers.Text;
using System.Collections.Generic;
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

    // The names this request has announced. The caller's list may change later.
    string[]? announced;

    // Without chunks there is no place for a trailer (RFC 9112 §7.1.2). A
    // name announced twice says nothing more, so it is taken for a mistake.
    static string[]? AnnounceTrailers(ClientUpload? upload)
    {
        if (upload?.Trailers is not { } trailers) return null;
        if (upload.Length != null) throw new InvalidDataException("Trailers need an upload without a length");
        if (trailers.Names is not { Count: > 0 and <= Limits.Fields } || trailers.Read == null)
            throw new InvalidDataException("Expected trailer names and a way to read them");
        string[] names = [.. trailers.Names];
        for (int i = 0; i < names.Length; i++)
            if (!TrailerName(names[i]) || Announced(names.AsSpan(0, i), names[i]))
                throw new InvalidDataException("Repeated or unsupported trailer name");
        return names;
    }

    static bool Announced(ReadOnlySpan<string> names, string name)
    {
        foreach (var known in names)
            if (string.Equals(known, name, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    // Stage the last chunk and the whole trailer section. A bad field throws
    // before any of it is sent, so the server never sees a complete request.
    void StageLastChunk(IReadOnlyList<HttpField>? trailers)
    {
        output.Reset();
        output.Append("0\r\n"u8);
        int start = output.Count, count = 0;
        if (trailers != null)
            foreach (var (name, value) in trailers)
            {
                if (++count > Limits.Fields || !Announced(announced, name))
                    throw new InvalidDataException("Too many trailers, or one that was not announced");
                output.Field(name, value, start);
            }
        output.Append("\r\n"u8);
        if (output.Count - start > Limits.SectionBytes) throw new InvalidDataException("Trailers too large");
    }

    async Task WriteSourceAsync(ClientUpload upload, long limit, bool expect,
        CancellationTokenSource exchange, CancellationToken cancellation)
    {
        bool chunked = upload.Length == null;
        long remaining = upload.Length ?? limit;
        const int block = Limits.ReadBufferBytes;
        // Reserve room for eight hex digits and CRLF. Right-align the
        // size in the gap so the payload stays in place for a single write.
        const int prefix = 8 + 2;
        const int capacity = block - prefix - 2;
        int overhead = Limits.ChunkOverhead - "0\r\n\r\n"u8.Length;
        bool sending = false; // Everything else that can fail here is the caller's.
        var storage = ArrayPool<byte>.Shared.Rent(block);
        try
        {
            while (true)
            {
                cancellation.ThrowIfCancellationRequested();
                int window = SourceWindow(chunked, (int)Math.Min(remaining, block), chunked ? capacity : block);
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
                    var trailers = upload.Trailers is { } late ? await late.Read(cancellation) ??
                        throw new InvalidDataException("No trailers") : null;
                    cancellation.ThrowIfCancellationRequested();
                    StageLastChunk(trailers);
                    sending = true;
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
                    // A larger limit has room for any number of chunks, as when we read.
                    if (limit > Limits.BodyBytes) overhead = Math.Min(Limits.ChunkOverhead, overhead + 16 + 2 * count);
                }
                sending = true;
                await transport.WriteAsync(frame, cancellation);
                remaining -= count;
                if (chunked || remaining != 0) await transport.FlushAsync(cancellation);
                sending = false;
            }
            sending = true;
            await transport.FlushAsync(cancellation);
        }
        catch
        {
            // A peer may wait forever for the missing suffix. Interrupt its
            // pending response read. A refusal already cancelled just this
            // writer and must still be allowed to deliver its response body.
            if (!cancellation.IsCancellationRequested)
            {
                if (!sending) CallerFailed = true;
                exchange.Cancel();
            }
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
