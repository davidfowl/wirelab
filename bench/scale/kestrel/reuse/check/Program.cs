using System.Reflection;
using System.Text;

var library = Assembly.LoadFile(Path.GetFullPath(args[0]));
var owned = library.GetType("Wire", true)!
    .GetMethod("Owned", BindingFlags.NonPublic | BindingFlags.Static)!.CreateDelegate<Owned>();
var encoding = args[1] == "host" ? Encoding.Latin1 : Encoding.ASCII;
foreach (var before in args.Skip(2).Prepend(null))
{
    string? remembered = null;
    if (before != null)
        owned(Encoding.ASCII.GetBytes(before), ref remembered, encoding);
    foreach (var raw in args.Skip(2))
    {
        string? prior = remembered;
        string current = owned(Encoding.ASCII.GetBytes(raw), ref prior, encoding);
        if (prior != null && !ReferenceEquals(prior, current))
            throw new InvalidOperationException("retained a different object");
        Console.WriteLine($"{current} {(prior == null ? 0 : 1)} {(ReferenceEquals(remembered, current) ? 1 : 0)}");
    }
}

delegate string Owned(ReadOnlySpan<byte> bytes, ref string? previous, Encoding encoding);
