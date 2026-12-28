"""Avoid exception unwinding only for a clean EOF between exchanges."""
from pathlib import Path
import sys

PIN = "90329ad4a6529c8af811299b0943bd151653144e"


def edit(tree):
    src = tree / "src/csharp"
    changes = (
        ("Wire.cs", "    async ValueTask Fill()", """    ValueTask Fill() => FillCore(allowIdleEof: false);

    async ValueTask FillCore(bool allowIdleEof)"""),
        ("Wire.cs", "        if (end == 0) throw new EndOfStreamException();", """        if (end == 0)
        {
            if (allowIdleEof && !active) return;
            throw new EndOfStreamException();
        }"""),
        ("Server.cs", """                await Fill();
                var line = await RequestLine(true);""", """                // RFC 9112 §9.3. EOF before a new exchange is an ordinary close.
                // The retry after a blank line still has an active exchange.
                await FillCore(allowIdleEof: true);
                if (end == 0) return;
                var line = await RequestLine(true);"""),
    )
    for name, before, after in changes:
        path = src / name
        source = path.read_text()
        if source.count(before) != 1:
            raise ValueError(f"review {name}")
        path.write_text(source.replace(before, after))


if __name__ == "__main__":
    edit(Path(sys.argv[1]))
