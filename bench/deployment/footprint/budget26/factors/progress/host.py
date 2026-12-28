"""Record three groups of handler entries. Export marks only after the final drain."""
from pathlib import Path
import sys

from ... import config
from ..run import GROUPS, PEERS, WAVES
from ....residency.progress.host import HANDLER, LOOP, RECORD, DUMP


def instrument(tree):
    config.prepare(tree)
    path = tree / "comparison/boundary/csharp/Program.cs"
    text = path.read_text()
    if text.count(HANDLER) != 1 or text.count(LOOP) != 1:
        raise ValueError("review diagnostic host")
    capacity = GROUPS * PEERS * (WAVES + 2)
    path.write_text(text.replace(HANDLER, RECORD.replace("CAPACITY", str(capacity)))
                    .replace(LOOP, LOOP + DUMP))


if __name__ == "__main__":
    instrument(Path(sys.argv[1]))
