using System;
using System.Text;
using Core = Http.__default;

if (args is ["--test"]) {
    Tests.Run();
    return 0;
}

// Read a single request. Report how many bytes belong to it.
var parser = new Framer();
var input = Console.OpenStandardInput();
var block = new byte[4096];
while (parser.Status == "need-more") {
    int n = input.Read(block);
    if (n == 0) break;
    parser.Feed(block.AsSpan(0, n));
}
Console.WriteLine($"{(parser.Status == "need-more" ? "incomplete" : parser.Status)} {parser.Position}");
return parser.Status == "done" ? 0 : 1;

public sealed class Framer {
    private Http._IState state = Core.Init();
    public int Position => (int)state.dtor_pos;
    public string Status => state.is_Done ? "done" : state.is_Reject ? "reject" : "need-more";

    // Latin-1 is a one-to-one mapping of octets, including binary body data.
    // The caller retains bytes after the returned offset in this block.
    public int Feed(ReadOnlySpan<byte> block) {
        int before = Position;
        state = Core.Feed(state, Dafny.Sequence<char>.FromString(Encoding.Latin1.GetString(block)));
        return Position - before;
    }
}
