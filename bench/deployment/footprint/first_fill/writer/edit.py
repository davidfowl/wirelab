"""Apply two previous experiments together to an extracted server tree."""
from pathlib import Path
import sys

from bench.csharp.idle_buffers.capacity.build import GROW, SMALL
from ..edit import edit as first_read

PIN = "e97c19116c06a5eaff883df6c3e7c0f90c47b65a"


def apply(tree):
    first_read(tree)
    for name, before, after in (SMALL, GROW):
        path = tree / "src/csharp" / name
        text = path.read_text()
        if text.count(before) != 1:
            raise ValueError(f"review {name}")
        path.write_text(text.replace(before, after))


if __name__ == "__main__":
    apply(Path(sys.argv[1]))
