// Check the .NET primitives used by Wire.Chunk before its extension loop.
using System;
using System.Buffers.Text;
using System.Text;

const int LineBytes = 8192; // Http11.Limits.LineBytes, excluding CRLF
byte[] line = new byte[LineBytes];
int fits = 0, overflow = 0, missing = 0;

static int Digit(int b) => b switch
{
    >= '0' and <= '9' => b - '0',
    >= 'A' and <= 'F' => b - 'A' + 10,
    >= 'a' and <= 'f' => b - 'a' + 10,
    _ => -1
};

void Check(int length)
{
    ReadOnlySpan<byte> input = line.AsSpan(0, length);
    int end = 0;
    UInt128 exact = 0;
    foreach (byte b in input)
    {
        int digit = Digit(b);
        if (digit < 0) break;
        // Once too big, appending a digit can never make the value fit.
        // Continue scanning to locate the entire prefix without wrapping.
        if (exact <= ulong.MaxValue) exact = exact * 16 + (UInt128)digit;
        end++;
    }
    bool expected = end > 0 && exact <= ulong.MaxValue;
    bool parsed = Utf8Parser.TryParse(input, out ulong value, out int used, 'X');
    if (parsed != expected || (parsed && (value != exact || used != end)))
        throw new Exception($"bytes={Convert.ToHexString(input)} prefix={end} fits={expected} " +
                            $"expected={exact} parsed={parsed} value={value} consumed={used}");
    if (end == 0) missing++;
    else if (expected) fits++;
    else overflow++;
}

// Try EOF and every next octet, alone and before an extension with a hex digit.
void Sweep(int prefix)
{
    Check(prefix);
    if (prefix == LineBytes) return;
    for (int next = 0; next < 256; next++)
    {
        line[prefix] = (byte)next;
        Check(prefix + 1);
        if (prefix + 3 <= LineBytes)
        {
            line[prefix + 1] = (byte)';';
            line[prefix + 2] = (byte)'A';
            Check(prefix + 3);
        }
    }
}

for (int b = 0; b < 256; b++)
    if (char.IsAsciiHexDigit((char)b) != (Digit(b) >= 0))
        throw new Exception($"IsAsciiHexDigit disagrees at {b:X2}");
Sweep(0);

// Vary each nibble in both cases through the seventeenth (overflow) position.
for (int width = 1; width <= 17; width++)
{
    line.AsSpan(0, width).Fill((byte)'0');
    for (int i = 0; i < width; i++)
    {
        foreach (byte b in "0123456789ABCDEFabcdef"u8)
        {
            line[i] = b;
            Sweep(width);
        }
        line[i] = (byte)'0';
    }
}

// Check every all-zero length, then the content, UInt32 and UInt64 boundaries with
// and without leading zero padding up to the exact line budget.
line.AsSpan().Fill((byte)'0');
for (int length = 1; length <= LineBytes; length++) Check(length);
foreach (string digits in new[] { "0", "1", "fFfFfF", "1000000", "1000001", "0fffffff",
                                "10000000", "FfFfFfFe", "ffffffff", "100000000", "FFFFFFFFF",
                                "4000000000000", "4000000000001", "FfFfFfFfFfFfFfFe", "ffffffffffffffff",
                                "10000000000000000", "FFFFFFFFFFFFFFFFF" })
{
    foreach (int width in new[] { digits.Length, LineBytes - 3, LineBytes - 1, LineBytes })
    {
        int pad = width - digits.Length;
        line.AsSpan(0, pad).Fill((byte)'0');
        Encoding.ASCII.GetBytes(digits, line.AsSpan(pad));
        Sweep(width);
    }
}
Console.WriteLine($".NET {Environment.Version}: 256 digit classifications, {fits} exact values and consumed lengths, " +
                  $"{overflow} overflows, {missing} absent prefixes ({fits + overflow + missing} spans).");
