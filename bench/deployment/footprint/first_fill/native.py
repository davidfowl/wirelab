"""Exercise the two ordinary Native AOT hosts outside the timed intervals."""
from pathlib import Path
import sys

from bench.deployment.heap.check import suffix
from comparison.boundary import run as boundary
from .run import BUILDS, baseline


def check(work):
    sequences = boundary.histories()
    for arm in BUILDS:
        with baseline.host(work / arm, "stock", False):
            port = baseline.PORT
            suffix(port)
            boundary.check_pipeline("C#", port)
            boundary.check_links("C#", port)
            boundary.check_replacement("C#", port)
            boundary.check_lengths("C#", port)
            for rows in sequences:
                boundary.check_history(port, rows)
        print(arm, "passed suffix, pipelines, links, replacement, lengths and 16 Lean histories")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("response checks require assertions")
    check(Path(sys.argv[1]).resolve())
