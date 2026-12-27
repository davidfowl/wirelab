"""Check handler entry, body reservation, terminal outcome and wire for each schedule."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys

from ...run import setting
from .hold import VERSIONS

FIELDS = ("version,action,length,ticks,free_before,free_held,free_after,calls,cancelled,"
          "outcome,shutdown,wire").split(",")
CAPACITY = 65536
SECOND = 10_000_000


def cases():
    for version in VERSIONS:
        for action in ("abort", "expire", "drain", "late"):
            yield version, action, CAPACITY, 0
        for size, ticks in ((0, 8 * SECOND), (65535, 8 * SECOND), (65536, 8 * SECOND),
                            (65536, 9 * SECOND - 1), (65536, 9 * SECOND), (65536, 9 * SECOND + 1)):
            yield version, "elapsed", size, ticks


def expected(version, action, size, ticks):
    free = CAPACITY - size
    credit = free, free, CAPACITY
    if action in ("abort", "expire", "late"):
        calls = int(action == "late" or version == "no-token")
        result = "TimedOut" if action == "expire" else "Aborted"
        return *credit, calls, calls, "Cancelled", result, "empty"
    limit = (8 + size // 65536) * SECOND
    if action == "elapsed" and size > 0 and ticks >= limit and version != "no-clock":
        return *credit, 0, 0, "BodyTimeout", "Drained", "empty"
    return *credit, 1, 0, "Completed", "Drained", "ok"


def check(lines):
    rows = csv.reader(lines, strict=True)
    if next(rows, None) != FIELDS:
        raise ValueError("wrong header")
    for key, row in zip(cases(), rows, strict=True):
        want = list(map(str, (*key, *expected(*key))))
        if row != want:
            raise ValueError(f"expected {want}, got {row}")


def collect(work):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(FIELDS)
    with setting("inline"):
        for key in cases():
            version, *args = key
            command = ["dotnet", work / version / "publish/Probe.dll", *map(str, args)]
            result = subprocess.check_output(command, text=True, timeout=25)
            writer.writerow([*key, *result.strip().split(",")])
            sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path)
    parser.add_argument("path", nargs="?", type=Path, default=Path(__file__).with_name("queue.csv"))
    args = parser.parse_args()
    if args.collect:
        collect(args.collect)
    else:
        with args.path.open(newline="") as samples:
            check(samples)
        print("All queued schedules and controls matched.")
