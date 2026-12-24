using System;
using System.Buffers;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

// One instance owns the unread bytes on a connection. Stop at the first
// complete line so the next parser can consume any buffered suffix.
sealed partial class Wire(Stream transport, CancellationToken token)
{
    const int Limit = Http11.Limits.BodyBytes;
    readonly byte[] input = new byte[Http11.Limits.LineBytes];
    int pos, end;

    async ValueTask Fill()
    {
        if (pos < end) return;
        pos = 0;
        end = await transport.ReadAsync(input, token);
        if (end == 0) throw new EndOfStreamException();
    }

    ValueTask<string> Line() => ReadLine(Http11.Limits.LineBytes);

    // Derive the search set from the same checked table as the split reader.
    // This includes forbidden controls, not just the two line terminators.
    static readonly SearchValues<byte> LineStops = CreateLineStops();

    static SearchValues<byte> CreateLineStops()
    {
        Span<byte> stops = stackalloc byte[256];
        int count = 0;
        for (int i = 0; i < stops.Length; i++)
            if (LineTable.Step(i, 0) != 1) stops[count++] = (byte)i;
        return SearchValues.Create(stops[..count]);
    }

    // A miss leaves the cursor unchanged. The scalar path decides whether
    // the prefix needs another read or is already impossible. See BufferedLine.lean.
    static int BufferedLength(ReadOnlySpan<byte> available, int cap)
    {
        int n = available.IndexOfAny(LineStops);
        return n >= 0 && n <= cap && n + 1 < available.Length &&
            LineTable.Step(available[n], 0) == 2 && LineTable.Step(available[n + 1], 1) == 3
            ? n : -1;
    }

    // RFC 9112 §2.2 permits bare LF in heads. Kestrel tests both modes. We
    // require CRLF everywhere so field boundaries agree with the strict chunk
    // reader (§7.1). See CVE-2022-35256 and CVE-2025-22871 in evidence/LINES.md.
    async ValueTask<string> ReadLine(int cap)
    {
        if (pos == end) await Fill();
        int length = BufferedLength(input.AsSpan(pos, end - pos), cap);
        if (length >= 0)
        {
            // Latin-1 maps every octet to the same char as the scalar cast,
            // including obs-text (RFC 9110 §5.5). Never decode the suffix.
            string value = Encoding.Latin1.GetString(input, pos, length);
            pos += length + 2;
            return value;
        }

        var line = new StringBuilder();
        int afterCR = 0;
        while (true)
        {
            if (pos == end) await Fill();
            byte b = input[pos++];
            switch (LineTable.Step(b, afterCR))
            {
                case 1 when line.Length < cap: line.Append((char)b); break;
                case 2: afterCR = 1; break;
                case 3: return line.ToString();
                default: throw new InvalidDataException("Invalid HTTP line");
            }
        }
    }

    ValueTask Write(string s) => transport.WriteAsync(Encoding.ASCII.GetBytes(s), token);
}
