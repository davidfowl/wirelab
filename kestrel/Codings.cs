using System.Net.Http.Headers;
using Microsoft.Extensions.Primitives;

static class Codings
{
    // Preserve occurrence order and split only outside quoted parameters.
    public static (Transfer Coding, bool Unsupported) Classify(StringValues lines)
    {
        if (lines.Count == 0) return (Transfer.Absent, false);
        int state = 0, empty = 0;
        bool unsupported = false;
        foreach (var line in lines)
        {
            if (line == null) return (Transfer.Invalid, false);
            bool quoted = false;
            int start = 0;
            for (int i = 0; i <= line.Length; i++)
            {
                if (i < line.Length)
                {
                    if (quoted && line[i] == '\\') { i++; continue; }
                    if (line[i] == '"') quoted = !quoted;
                    if (quoted || line[i] != ',') continue;
                }
                if (quoted) return (Transfer.Invalid, false);
                var part = line[start..i].Trim(' ', '\t');
                start = i + 1;
                if (part.Length == 0)
                {
                    if (++empty > 16) return (Transfer.Invalid, false);
                    continue;
                }
                if (!TransferCodingHeaderValue.TryParse(part, out var value) ||
                    value.Parameters.Any(p => string.IsNullOrEmpty(p.Value)))
                    return (Transfer.Invalid, false);
                bool chunk = value.Value.Equals("chunked", StringComparison.OrdinalIgnoreCase);
                if (chunk && value.Parameters.Count != 0) return (Transfer.Invalid, false);
                unsupported |= !chunk;
                state = CodingTable.Step(state, chunk ? 1 : 0);
            }
            if (quoted) return (Transfer.Invalid, false);
        }
        return (state switch { 1 or 3 => Transfer.Other, 2 => Transfer.Chunked, _ => Transfer.Invalid }, unsupported);
    }
}
