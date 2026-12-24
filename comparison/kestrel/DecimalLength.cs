using Microsoft.Extensions.Primitives;

static class DecimalLength
{
    public const uint Limit = 16 * 1024 * 1024;
    public static uint Append(uint n, uint digit) => checked(n * 10u + digit);

    // Recheck Kestrel's exposed field before dispatch. Kestrel can reject
    // input before this method runs or normalize it to a single decimal.
    public static int Validate(StringValues lines, long? reported)
    {
        if (lines.Count == 0) return reported == null ? 0 : 400;
        string? prior = null;
        uint n = 0;
        foreach (var line in lines)
        {
            if (line == null) return 400;
            foreach (var item in line.Split(','))
            {
                var value = item.Trim(' ', '\t');
                if (value.Length == 0) return 400;
                n = 0;
                foreach (char c in value)
                {
                    if (c < '0' || c > '9') return 400;
                    if (n <= Limit) n = Append(n, (uint)(c - '0'));
                }
                var normalized = value.TrimStart('0');
                if (prior != null && normalized != prior) return 400;
                prior = normalized;
            }
        }
        if (n > Limit) return 413;
        return reported == n ? 0 : 400;
    }
}
