"""Keep only the Wire reference live across an idle readiness wait."""
from pathlib import Path
import sys

from ..edit import PIN, edit as retry, replace


def edit(tree):
    retry(tree)
    wire = tree / "src/csharp/Wire.cs"
    replace(wire, "if (waiting is not null && transport is WatchedStream watched)",
            "if (waiting is not null && transport is WatchedStream)")
    replace(wire, "var ready = watched.ReadAsync(", "var ready = transport.ReadAsync(")
    # Wire owns this same stream throughout. Reload the field after awaiting
    # so the async frame need not carry another reference across suspension.
    replace(wire, "while (!watched.Reader.ReadReady(", "while (!((WatchedStream)transport).Reader.ReadReady(")


if __name__ == "__main__":
    edit(Path(sys.argv[1]))
