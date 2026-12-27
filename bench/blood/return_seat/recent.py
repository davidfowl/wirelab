"""Revisit the one- and eight-arrival comparison with recently refreshed owners."""
import json
import os
from pathlib import Path
import sys

from ..eligibility.capture import failures, recent, require, wave


def points():
    for *args, name in recent():
        yield *args, "refill" if name == "age" else "stock"


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0 and 1")
    root = Path(sys.argv[1]).resolve()
    failed = False
    for point in points():
        row = wave(root, point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= bool(failures(row))
    sys.exit(int(failed))
