using System;
using System.Buffers;
using System.Globalization;
using System.IO;
using System.Text.Unicode;
using System.Threading;
using System.Threading.Tasks;

sealed partial class Wire
{
    static readonly byte[] CrLf = "\r\n"u8.ToArray();
    static readonly byte[] LastChunk = "0\r\n\r\n"u8.ToArray();
    static readonly byte[] LastChunkWithTrace = "0\r\nX-Trace: client\r\nX-Trace: done\r\n\r\n"u8.ToArray();
    static readonly byte[] TrailerStart = "0\r\n"u8.ToArray();

    internal ValueTask EndChunksAsync(bool trace = false) => WriteBytes(trace ? LastChunkWithTrace : LastChunk);

    // RFC 9112 §7.1. Format the length as hexadecimal ASCII directly into
    // the write buffer. The payload remains opaque, including non-UTF-8 data.
    internal async ValueTask WriteChunkAsync(ReadOnlyMemory<byte> bytes)
    {
        if (bytes.IsEmpty) return;
        byte[] header = ArrayPool<byte>.Shared.Rent(8 + 2);
        try
        {
            if (!Utf8.TryWrite(header, CultureInfo.InvariantCulture, $"{bytes.Length:x}\r\n", out int written))
                throw new InvalidDataException();
            await WriteBytes(header.AsMemory(0, written));
        }
        finally { ArrayPool<byte>.Shared.Return(header); }
        await WriteBytes(bytes);
        await WriteBytes(CrLf);
    }

    internal async ValueTask EndTrailersAsync(ReadOnlyMemory<byte> fields)
    {
        await WriteBytes(TrailerStart);
        await WriteBytes(fields);
    }

    // The command-line clients report a size, a status and size, or a
    // partial response interval. Bound the line by four integers and separators.
    static async ValueTask WriteSummaryAsync(Stream stream, CancellationToken token, long size,
        int? status = null, int? first = null, int last = 0)
    {
        byte[] line = ArrayPool<byte>.Shared.Rent(3 * 10 + 19 + 4);
        try
        {
            var culture = CultureInfo.InvariantCulture;
            int n;
            bool ok = first.HasValue ? Utf8.TryWrite(line, culture, $"{status.GetValueOrDefault()} {size} {first.Value}-{last}\n", out n)
                : status.HasValue ? Utf8.TryWrite(line, culture, $"{status.Value} {size}\n", out n)
                : Utf8.TryWrite(line, culture, $"{size}\n", out n);
            if (!ok) throw new InvalidDataException();
            await stream.WriteAsync(line.AsMemory(0, n), token);
        }
        finally { ArrayPool<byte>.Shared.Return(line); }
    }
}
