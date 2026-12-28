"""Private copy only. Start with 256 bytes and allow one growth to the original rent."""
from pathlib import Path
import sys

from ..edit import PIN


def edit(tree):
    path = tree / "src/csharp/Wire.cs"
    text = path.read_text()
    point = "    async ValueTask<ReadOnlyMemory<byte>> ReadMore(int cap, int stop)"
    changes = (
        (point, """    // RFC 9112 §2.2. Keep only the current line through the next parse.
    // A short fragment need not reserve the maximum configured line size.
    const int InitialLineStorage = 256;

    byte[] LineStorage(int count, int append)
    {
        int needed = count + append;
        if (splitLine is { } current && current.Length >= needed) return current;
        var next = ArrayPool<byte>.Shared.Rent(
            needed <= InitialLineStorage ? InitialLineStorage : Http11.Limits.LineBytes);
        if (splitLine is { } prior)
        {
            prior.AsSpan(0, count).CopyTo(next);
            ArrayPool<byte>.Shared.Return(prior, clearArray: true);
        }
        return splitLine = next;
    }

""" + point),
        ("""                splitLine ??= ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                input.AsSpan(pos, run).CopyTo(splitLine.AsSpan(count));""",
         """                input.AsSpan(pos, run).CopyTo(LineStorage(count, run).AsSpan(count));"""),
        ("""                    splitLine ??= ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                    splitLine[count++] = b;""",
         """                    LineStorage(count, 1)[count] = b;
                    count++;"""),
    )
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError("review pinned split reader")
        text = text.replace(old, new)
    path.write_text(text)


if __name__ == "__main__":
    edit(Path(sys.argv[1]))
