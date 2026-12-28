"""Request additional public GC configuration before any client connects."""
from pathlib import Path
import sys

from ..residency.limit.config import instrument


def prepare(tree):
    instrument(tree)
    host = tree / "comparison/boundary/csharp/Program.cs"
    source = host.read_text()
    key = 'or "GCHeapHardLimit"'
    if source.count(key) != 1:
        raise ValueError("review probe")
    host.write_text(source.replace(key, key + ' or "GCGen0MaxBudget" or "GCRegionSize"'))


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
