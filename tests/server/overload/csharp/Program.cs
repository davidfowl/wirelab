using System;
using System.Globalization;
using Http11;

// One independent transition per line. Only the test adapter handles text.
Span<uint> fields = stackalloc uint[8];
while (Console.ReadLine() is string line)
{
    int count = 0;
    foreach (var range in line.AsSpan().Split(' '))
        fields[count++] = uint.Parse(line.AsSpan(range), CultureInfo.InvariantCulture);
    if (count != fields.Length) throw new FormatException("Expected eight fields");
    var limits = new Pressure.Limits(fields[0], fields[1], fields[2], fields[3]);
    var state = new Pressure((AdmissionMode)fields[4], fields[5]);
    var next = state.Sample(limits, fields[6], fields[7]);
    Console.WriteLine(next is Pressure p ? $"{(uint)p.Mode} {p.CoolSamples}" : "invalid");
}
