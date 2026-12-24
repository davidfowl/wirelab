using System;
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

    // RFC 9112 §2.2 permits bare LF in heads. Kestrel tests both modes. We
    // require CRLF everywhere so field boundaries agree with the strict chunk
    // reader (§7.1). See CVE-2022-35256 and CVE-2025-22871 in evidence/LINES.md.
    async ValueTask<string> ReadLine(int cap)
    {
        var line = new StringBuilder();
        int afterCR = 0;
        while (true)
        {
            await Fill();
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
