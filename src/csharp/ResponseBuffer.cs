using System;
using System.Buffers;
using System.Buffers.Text;
using System.IO;
using System.Text;
using Http11;

sealed partial class Wire
{
    // One owner per connection. No memory escapes to the handler. A transport
    // may use a slice until its WriteAsync completes, including on error.
    ResponseBuffer output;

    struct ResponseBuffer : IDisposable
    {
        byte[]? storage;
        public int Count { get; private set; }
        public readonly int Free => (storage?.Length ?? 0) - Count;
        public readonly ReadOnlyMemory<byte> Written => storage.AsMemory(0, Count);

        Span<byte> Reserve(int length)
        {
            if (length > Free)
            {
                int capacity = storage == null ? Limits.LineBytes : storage.Length * 2;
                var next = ArrayPool<byte>.Shared.Rent(Math.Max(checked(Count + length), capacity));
                if (storage != null)
                {
                    storage.AsSpan(0, Count).CopyTo(next);
                    ArrayPool<byte>.Shared.Return(storage, clearArray: true);
                }
                storage = next;
            }
            return storage.AsSpan(Count, length);
        }

        public void Append(ReadOnlySpan<byte> value)
        {
            value.CopyTo(Reserve(value.Length));
            Count += value.Length;
        }

        public void Generate(HttpResponse response)
        {
            int size = response.ContentLength;
            if (response.Fill(Reserve(size)) != size) throw new InvalidDataException();
            Count += size;
        }

        public void Field(string name, string value, int sectionStart)
        {
            ValidateField(name, value);
            // RFC 9112 §5. Count ": " and CRLF before reserving room.
            int size = name.Length + value.Length + 4;
            if (Count - sectionStart + size > Limits.SectionBytes) throw new InvalidDataException();
            var line = Reserve(size);
            if (Ascii.FromUtf16(name, line, out _) != OperationStatus.Done ||
                Ascii.FromUtf16(value, line[(name.Length + 2)..], out _) != OperationStatus.Done)
                throw new InvalidDataException();
            ": "u8.CopyTo(line[name.Length..]);
            "\r\n"u8.CopyTo(line[^2..]);
            Count += size;
        }

        public void Number(int value, char format = 'D')
        {
            // Nonnegative Int32 needs at most ten decimal or eight hex digits.
            if (!Utf8Formatter.TryFormat(value, Reserve(10), out int written, format))
                throw new InvalidDataException();
            Count += written;
        }

        public void Start(int status, bool close)
        {
            Append("HTTP/1.1 "u8);
            Number(status);
            Append(status == 200 ? " OK\r\nDate: "u8 : " \r\nDate: "u8);
            // RFC 9110 §5.6.7. IMF-fixdate is exactly 29 ASCII octets in UTC.
            if (!Utf8Formatter.TryFormat(DateTime.UtcNow, Reserve(29), out int written, 'R') || written != 29)
                throw new InvalidDataException();
            Count += written;
            Append(close ? "\r\nConnection: close\r\n"u8 : "\r\n"u8);
        }

        public void Reset()
        {
            // Avoid retaining a large header block for an idle connection.
            if (storage?.Length > Limits.LineBytes) Dispose();
            else Count = 0;
        }

        public void Dispose()
        {
            if (storage != null) ArrayPool<byte>.Shared.Return(storage, clearArray: true);
            storage = null;
            Count = 0;
        }
    }
}
