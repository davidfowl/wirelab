"""Check every paired exchange before keeping only per-wave summaries."""
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import sys

from ..progress import report as previous
from ..progress.capture import PEERS, PERIOD, WAVES
from ..report import require

HERE = Path(__file__).parent
FIELDS = ("dispatch", "write", "returned_in_time", "read", "complete")


def flags(origin, deadline, item):
    w, s, e, r, f = item
    return (w <= deadline, s <= origin + deadline, e <= origin + deadline,
            r <= deadline, f <= deadline)


def state(bits):
    wrote, called, returned, status, checked = bits
    if not wrote:
        return "dispatch"
    if not called:
        return "waiting"
    if not status:
        return "returned" if returned else "sending"
    return "checked" if checked else "status"


def verdict(lo, hi, deadline, item):
    return (flags(lo, deadline, item), flags(hi, deadline, item))


def verify(cases):
    lines, expected = [], []
    for lo, hi, deadline, item in cases:
        lines.append(" ".join(map(str, (lo, hi, deadline, *item))))
        expected.append(" ".join(map(state, verdict(lo, hi, deadline, item))))
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Reply.lean"],
                                     input="\n".join(lines) + "\n", text=True, timeout=180)
    require(result.splitlines() == expected, "Lean and Python disagree")
    return len(expected)


def reduce(row):
    records = row.pop("records")
    require(len(records) == WAVES and all(len(wave) == PEERS for wave in records), "timed GET count")
    lo, hi = row["origin"]
    _, _, go, done, _, _ = row["sample_times"]
    left, right = 0, done - go - row["wall_ns"]
    groups = []
    reversals = []
    possible = 0
    for i, wave in enumerate(records, 1):
        buckets = defaultdict(list)
        for item in wave:
            w, s, e, r, f = item
            left, right = max(left, s - r), min(right, s - w)
            if e > hi + f:
                reversals.append([i - 1, item])
            possible += e > lo + f
            buckets[verdict(lo, hi, i * PERIOD, item)].append(item)
        # Keep a genuine request (the last check per bucket) for Vigil.
        # Minima and maxima bound all stamps but can mix different requests.
        groups.append([[len(group), list(map(min, zip(*group))), list(map(max, zip(*group))),
                        max(group, key=lambda x: x[-1])] for group in buckets.values()])
    require((lo, hi) == (left, right), "clock intersection")
    n = verify((lo, hi, i * PERIOD, item) for i, wave in enumerate(records, 1) for item in wave)
    row.update(groups=groups, reversals=reversals, possible=possible)
    return n


def archive(source, output, root):
    rows = previous.read(source, root)
    total = 0
    for row in rows:
        total += reduce(row)
        print(row["batch"], row["arm"], total, "GETs checked with Lean", flush=True)
    with source.open() as log, output.open("x") as dest:
        dest.write(next(log))
        for row in rows:
            print(json.dumps(row, separators=(",", ":")), file=dest)


if __name__ == "__main__":
    archive(*map(Path, sys.argv[1:]))
