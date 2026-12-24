using System.Text;

// Kestrel 11.0.1 calls GetChars on the OWS-trimmed Content-Length bytes
// before trying to parse a signed Int64. This decoder is field-specific.
// Invalid input produces a nonnumeric replacement so Kestrel owns the
// normal 400 and close path. Never truncate an oversized number to fit.
sealed class LengthEncoding : ASCIIEncoding
{
    public static readonly LengthEncoding Instance = new();
    private LengthEncoding() { }

    public static bool IsDigit(byte b) => unchecked((uint)(b - 48)) < 10u;

    public override int GetChars(ReadOnlySpan<byte> bytes, Span<char> chars)
    {
        if (bytes.IsEmpty) return 0;
        int start = 0;
        while (start < bytes.Length - 1 && bytes[start] == (byte)'0') start++;
        var digits = bytes[start..];
        if (digits.Length > 19 || digits.Length > chars.Length)
            return Invalid(chars);
        for (int i = 0; i < digits.Length; i++)
        {
            if (!IsDigit(digits[i])) return Invalid(chars);
            chars[i] = (char)digits[i];
        }
        return digits.Length;
    }

    private static int Invalid(Span<char> chars)
    {
        if (chars.IsEmpty) throw new ArgumentException("Destination is empty", nameof(chars));
        chars[0] = '?';
        return 1;
    }
}
