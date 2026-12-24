using System.Text;

static class LengthEncodingChecks
{
    public static void Run()
    {
        Encoding decoder = LengthEncoding.Instance;
        Span<char> output = stackalloc char[20];
        byte[] input = "102"u8.ToArray();
        for (int i = 0; i <= byte.MaxValue; i++)
        {
            input[1] = (byte)i;
            int n = decoder.GetChars(input, output);
            bool correct = i is >= 48 and <= 57
                ? n == 3 && output[0] == '1' && output[1] == i && output[2] == '2'
                : n == 1 && output[0] == '?';
            if (!correct) throw new InvalidDataException($"Bad classification of octet {i}");
        }
        foreach (var (raw, expected) in new (string,string)[] {
            ("", ""), ("+3","?"), ("-0","?"), ("0+1","?"),
            (new string('0',8192),"0"), (new string('0',8192)+"7","7"),
            ("9223372036854775807","9223372036854775807"),
            ("10000000000000000000","?"), (new string('9',8192),"?")
        })
        {
            int n = decoder.GetChars(Encoding.ASCII.GetBytes(raw), output);
            if (!output[..n].SequenceEqual(expected))
                throw new InvalidDataException("Unexpected Content-Length conversion");
        }
        Console.WriteLine("Kestrel length decoder passed all 256 interior octets and nine boundary cases");
    }
}
