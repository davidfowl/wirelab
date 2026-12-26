"""Check reader accounting against the enclosing window on each launch."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median
import subprocess

from ..replay import ORDER, check, samples

HERE = Path(__file__).parent


def bounds(elapsed, span, cpu, wait):
    if cpu + wait > elapsed:
        return None
    return tuple(n for charge in (wait, cpu, cpu + wait)
                 for n in (max(0, charge - (elapsed - span)), min(charge, span)))


def window(t, pair, width=5):
    first, last = pair
    if any(len(s) != width or any(type(n) is not int for n in s) or min(s[2:]) < 0 for s in pair):
        raise ValueError("reader fields")
    if not (t["offered"] <= first[0] <= first[1] <= t["armed"] <= 0 <= t["write"]
            <= t["reply"] <= last[0] <= last[1] <= t["sent"]):
        raise ValueError("misplaced reader sample")
    counters = [y - x for x, y in zip(first[2:], last[2:], strict=True)]
    if min(counters) < 0:
        raise ValueError("reversed reader counter")
    elapsed = last[1] - first[0]
    span = t["reply"] - t["write"]
    probe = first[1] - first[0] + last[1] - last[0]
    execution, wait, _, *direct = counters
    return [(elapsed, span, cpu, wait) for cpu in (execution, *direct)], probe


def process_limit(row):
    # placement.measure takes process_time_ns before and after the
    # measured loop. The direct thread clock spans even the gaps between
    # launches. A schedstat delta can include charges outside these reads.
    samples = row["readerClock"]
    total = samples[-1][1][5] - samples[0][0][5]
    if type(row["clientCpuNs"]) is not int or not 0 <= total <= row["clientCpuNs"]:
        raise ValueError("reader exceeds process CPU")


def verify(rows, thread=False):
    check(rows)
    groups = defaultdict(list)
    cases = []
    width = 6 if thread else 5
    previous = [0] * (width - 2)
    for row, times in samples(rows, ORDER):
        for t, pair in zip(times, row["readerClock"], strict=True):
            readings, probe = window(t, pair, width)
            if any(a > b for a, b in zip(previous, pair[0][2:], strict=True)):
                raise ValueError("counter reversed between launches")
            previous = pair[1][2:]
            for clock, args in zip(("schedstat", "thread"), readings):
                limits = bounds(*args)
                cases.append((args, limits))
                groups[clock, row["queued"], row["reader"], row["arm"]].append((args, probe, limits, t))
        if thread:
            process_limit(row)
    outputs = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Window.lean",
                                      *(",".join(map(str, args)) for args, _ in cases)],
                                     text=True, timeout=90).splitlines()
    expected = ["invalid" if limits is None else " ".join(map(str, limits)) for _, limits in cases]
    if outputs != expected:
        raise ValueError("Lean attribution disagreement")
    return groups


def report(groups):
    pooled = defaultdict(list)
    for (clock, queued, placement, _), group in groups.items():
        pooled[clock, queued, placement, "both"].extend(group)
    print("clock queue reader arm | launches | infeasible | CPU over | positive wait | positive lower | "
          "reply before write resume | read after write resume | median us: span CPU wait probe")
    for key, group in sorted((groups | pooled).items()):
        print(*key, len(group), sum(limits is None for _, _, limits, _ in group),
              sum(args[2] > args[0] for args, *_ in group),
              sum(args[3] > 0 for args, *_ in group),
              sum(limits is not None and limits[0] > 0 for _, _, limits, _ in group),
              sum(t["reply"] < t["written"] for *_, t in group),
              sum(t["receive"] > t["written"] for *_, t in group),
              *(round(median(args[i] for args, *_ in group) / 1000, 2) for i in (1, 2, 3)),
              round(median(probe for _, probe, *_ in group) / 1000, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--thread", action="store_true", help="require both CPU readings")
    args = parser.parse_args()
    report(verify([json.loads(line) for line in args.archive.read_text().splitlines()], args.thread))
