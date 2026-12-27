"""Inline exactly the first Fill in a private copy of Session."""
from pathlib import Path
import sys
from textwrap import indent

PIN = "caf0ee6877307c9a02be6fb04cfbd654a7b7c445"


def inline(wire, server):
    start = """    async ValueTask Fill()
    {
        if (pos < end)
        {
            Arrive();
            return;
        }
"""
    _, body = wire.split(start)
    rest, _ = body.split("\n    }\n\n    // Status lines still consume text.")
    site = "                await Fill();\n                var line = await RequestLine(true);"
    if not rest.endswith("        Arrive();") or server.count(site) != 1 or "return;" in rest:
        raise ValueError("review first fill")
    # Leaving Fill used to continue with RequestLine. An inlined return
    # would end the entire session and drop the pipelined successor.
    replacement = """                if (pos < end)
                {
                    Arrive();
                }
                else
                {
""" + indent(rest, " " * 12) + """
                }
                var line = await RequestLine(true);"""
    return server.replace(site, replacement)


def edit(tree):
    source = tree / "src/csharp"
    path = source / "Server.cs"
    path.write_text(inline((source / "Wire.cs").read_text(), path.read_text()))


if __name__ == "__main__":
    edit(Path(sys.argv[1]))
