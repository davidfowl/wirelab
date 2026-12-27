"""Walk private heaps only after the measured traffic has stopped."""
import json
import os
from pathlib import Path
import sys

from .. import run


def order():
    cases = [(arm, peers) for peers in (0, 4, 1000) for arm in ("base", "four")]
    for batch, pairs in enumerate((cases, reversed(cases)), 1):
        for arm, peers in pairs:
            yield batch, arm, peers


def main(work):
    with (work / "heap.jsonl").open("x") as out:
        for batch, arm, peers in order():
            print(batch, arm, peers, flush=True)
            row = run.measure(work / arm, batch, "jit-probe", peers, 1024)
            print(json.dumps(dict(row, policy=arm), separators=(",", ":")), file=out, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    main(Path(sys.argv[1]).resolve())
