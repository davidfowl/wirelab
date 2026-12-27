"""Export the measured stamps and the Python decomposition for Lean."""
import json
import lzma
from pathlib import Path
import sys

from .report import read, split


def export(path):
    with lzma.open(path, "rt") as stream:
        rows = list(stream)
    for row, report in zip(rows, read(rows), strict=True):
        for batch, summary in zip(json.loads(row)["batches"], report["batches"], strict=True):
            window = batch["window_ms"] * 1_000_000
            stamps = batch["stamps"]
            parts = split(stamps, window)
            print(window, *(n for pair, fields in zip(stamps, parts, strict=True)
                            for n in (*pair, *fields)),
                  *(summary[k] for k in ("timely", "queued", "unsent", "pending")))


if __name__ == "__main__":
    export(Path(sys.argv[1]))
