"""Use the mixed-traffic arithmetic checker with the standby schedule."""
import lzma
from pathlib import Path
import sys

from ..mixed.report import split
from .report import read


if __name__ == "__main__":
    with lzma.open(Path(sys.argv[1]), "rt") as stream:
        for row in read(stream):
            for stage in row["stages"]:
                stamps = stage["traffic"]["stamps"]
                summary = stage["data"]
                window = summary["window_ms"] * 1_000_000
                print(window, *(n for pair, fields in zip(stamps, split(stamps, window), strict=True)
                                for n in (*pair, *fields)),
                      *(summary[k] for k in ("timely", "queued", "unsent", "pending")))
