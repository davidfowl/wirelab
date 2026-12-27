"""Replay the predeclared local decision on every complete cell of #234."""
from collections import defaultdict
import gzip
import json
from pathlib import Path
import re
from statistics import median
import sys

from ..native.repeat.replay import CYCLES, process
from .capture import JIT, schedule

MS = 1_000_000


def checked(rows):
    seen = set()
    pins = None
    cells = defaultdict(list)
    errors = []
    for index, (row, point) in enumerate(zip(rows, schedule(), strict=True), 1):
        trial, placement, first, observer = point
        if type(row["first"]) is not int or row["first"] != first or row["observer"] != observer:
            raise ValueError("wrong depth order or observer")
        if pins is None:
            pins = row["hashes"]
            if (set(pins) != set(JIT) or len(set(pins.values())) != len(JIT)
                    or not all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values())):
                raise ValueError("invalid build identities")
        if row["hashes"] != pins:
            raise ValueError("build changed")
        drops = []
        batches = process(row, (trial, placement, "jit"), queues=(first, 129 - first),
                          counters=observer == "counters", peak_errors=drops)
        for batch, (depth, stats, stamps) in zip(row["batches"], batches, strict=True):
            for t in batch["warmups"] + batch["measured"]:
                if not t["start"] < t["front"] < t["reply"]:
                    raise ValueError("unresolved front interval")
            for stamp in stamps:
                if stamp in seen:
                    raise ValueError("repeated launch")
                seen.add(stamp)
            stats["warm"] = [max(t["reply"], t["last"]) - t["start"] for t in batch["warmups"]]
            cells[placement, first, observer, depth].append(stats)
        errors.extend((index, old, new) for old, new in drops)
    return cells, errors


def rank(values, percent):
    return sorted(values)[(percent * len(values) - 1) // 100]


def joint_hits(pairs):
    return sum(r <= 3 * MS and h <= 10 * MS for r, h in pairs)


def evaluate(pairs, warm):
    if len(pairs) != 300 or len(warm) != 60:
        raise ValueError("expected 300 measurements and 60 warmups per cell")
    slower = [max(pair) for pair in pairs]
    hits = joint_hits(pairs)
    p95, p99 = rank(slower, 95), rank(slower, 99)
    worst = max(max(slower), max(warm))
    accepted = (2 * hits >= len(pairs) and p95 <= 30 * MS and p99 <= 100 * MS
                and worst < 1000 * MS)
    return accepted, hits, p95, p99, worst


def timing_report(cells):
    passed = True
    print("reader first observer depth hits reply50 last50 joint95 joint99 max+warm result")
    for key, group in sorted(cells.items()):
        pairs = [pair for batch in group for pair in batch["pairs"]]
        warm = [v for batch in group for v in batch["warm"]]
        ok, hits, p95, p99, worst = evaluate(pairs, warm)
        passed &= ok
        times = [rank(list(clock), 50) for clock in zip(*pairs)] + [p95, p99, worst]
        print(*key, hits, *(f"{v/MS:.3f}" for v in times), "pass" if ok else "FAIL")

    print("reader first observer depth metric unit min median max across processes")
    for key, group in sorted(cells.items()):
        for name in group[0]:
            if name in ("pairs", "warm", "over", "excess"):
                continue
            unit, divisor = "ms", MS
            if name in ("cpu", "client"):
                unit, divisor = "ms/start", CYCLES * MS
            elif name == "allocated":
                unit, divisor = "bytes/start", CYCLES
            elif name in ("rss", "peak"):
                unit, divisor = "MiB", 2 ** 20
            values = [s[name] / divisor for s in group]
            print(*key, name, unit, *(f"{f(values):.3f}" for f in (min, median, max)))
    # Descriptive only. The gate above never pools placements or depths.
    for depth in (1, 128):
        batches = [s for key, group in cells.items() if key[-1] == depth for s in group]
        pairs = [pair for b in batches for pair in b["pairs"]]
        print("depth", depth, "joint hits", joint_hits(pairs), "of", len(pairs),
              "minima (ns)", *map(min, zip(*pairs)), "max measured (ns)", max(map(max, pairs)))
        for name, divisor in [("reply", MS), ("last", MS), ("front", MS), ("wait", MS),
                              ("launch", MS), ("cpu", MS * CYCLES), ("client", MS * CYCLES),
                              ("allocated", CYCLES)]:
            values = [b[name] / divisor for b in batches]
            print(depth, name, *(f"{f(values):.3f}" for f in (min, median, max)))
    return passed


def report(cells, errors):
    passed = timing_report(cells)
    for index, old, new in errors:
        print(f"REJECT process {index}: peak working set fell from {old} to {new} bytes")
    return passed and not errors


def read(path):
    with (gzip.open(path, "rt") if path.suffix == ".gz" else path.open()) as stream:
        return checked(json.loads(line) for line in stream)


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("starts.jsonl.gz")
    if not report(*read(path)):
        raise SystemExit("startup evidence rejected")
