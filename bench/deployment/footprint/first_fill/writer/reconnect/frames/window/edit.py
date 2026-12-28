"""Apply the receive-window experiment only to a clean temporary export."""
from pathlib import Path
import sys

from ..edit import PIN


def edit(tree):
    path = tree / "src/csharp/Wire.cs"
    source = path.read_text()
    changes = (
        ("        int count = 0;\n        int afterCR = 0;", """        // A client can also be active. Only compact server input, with
        // exclusive ownership of this line until its synchronous parse.
        bool compact = active && !ReferenceEquals(options, ClientDefaults);
        int count = 0;
        int afterCR = 0;"""),
        ("""                await Fill();
                // After CR""", """                if (compact && splitLine is null && count > 0 && count < Http11.Limits.ReadBufferBytes)
                {
                    // This is an active line. Never begin a new idle wait or
                    // offer an empty destination as a read for more bytes.
                    token.ThrowIfCancellationRequested();
                    pos = count;
                    int received = await transport.ReadAsync(ReadWindow[count..], token);
                    end = count + received;
                    if (received == 0) throw new EndOfStreamException();
                    Arrive();
                }
                else
                {
                    // At the exact limit the terminator still needs room.
                    // Preserve the full prefix for overlong status selection.
                    if (count != 0 && splitLine is null)
                    {
                        splitLine = ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                        input.AsSpan(0, count).CopyTo(splitLine);
                    }
                    await Fill();
                }
                // After CR"""),
        ("""                splitLine ??= ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                input.AsSpan(pos, run).CopyTo(splitLine.AsSpan(count));""",
         """                // count <= pos. CopyTo permits overlap and leaves the suffix intact.
                if (!compact) splitLine ??= ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                if (splitLine != null || pos != count)
                    input.AsSpan(pos, run).CopyTo((splitLine ?? input).AsSpan(count));"""),
        ("""                    splitLine ??= ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                    splitLine[count++] = b;""", """                    if (!compact) splitLine ??= ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                    (splitLine ?? input)[count++] = b;"""),
        ("splitLine!.AsMemory(0, count)", "(splitLine ?? input).AsMemory(0, count)"),
    )
    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError("review pinned ReadMore")
        source = source.replace(before, after)
    path.write_text(source)


if __name__ == "__main__":
    edit(Path(sys.argv[1]))
