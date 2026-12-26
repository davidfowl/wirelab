"""Replay checked request pairs without subtracting unrelated percentiles."""
import argparse
import gzip
import json
from pathlib import Path
from statistics import median
from typing import NamedTuple

from ....capacity.run import MEASURE, PEERS, WARM, builds
from ...burst import schedule

HERE = Path(__file__).parent
KINDS = builds("adaptive")


class Turn(NamedTuple):
    elapsed: int
    setup: int
    exchange: int
    head: int
    reply: int
    prewrite: int
    outside: int
    write: int
    gap: int = 0


def measured(peers, counts=(WARM, MEASURE, PEERS), *, split=False):
    if len(peers) != counts[2]:
        raise ValueError("wrong peer count")
    width = None
    has_zero = False
    seen = [0, 0, 0]
    turns = []
    for group in peers:
        phases = []
        for row in group:
            if len(row) != (7 if split else 6) or any(type(t) is not int or t < 0 for t in row):
                raise ValueError("invalid stamp")
            phase, setup, exchange, head, reply, write = row[:6]
            if phase > 2 or exchange == 0 or head + reply > exchange:
                raise ValueError("invalid phase or nested span")
            outside = exchange - head - reply
            gap = row[6] if split else 0
            if split:
                slack = outside - gap
                if slack < 0:
                    raise ValueError("impossible clock offset")
                width = slack if width is None else min(slack, width)
                has_zero |= gap == 0
            phases.append(phase)
            seen[phase] += 1
            if phase == 1:
                turns.append(Turn(setup + exchange, setup, exchange, head, reply,
                                  head + reply, outside, write, gap))
        if phases != sorted(phases) or set(phases) != {0, 1, 2} or phases.count(2) != 1:
            raise ValueError("missing, repeated or unordered socket phase")
    if tuple(seen) != counts:
        raise ValueError("incomplete trial")
    if split and not has_zero:
        raise ValueError("missing minimum gap")
    return turns, width


def percentile(values, percent):
    return sorted(values)[(len(values) - 1) * percent // 100]


def summarize(turns, width=None):
    result = {}
    for name, times in zip(Turn._fields, zip(*turns), strict=True):
        if name == "gap":
            continue
        for p in (50, 99):
            result[f"{name}{p}"] = percentile(times, p) / 1000
    slow = sorted(turns, key=lambda row: -row.elapsed)[:len(turns) // 100]
    total = sum(row.elapsed for row in slow)
    result["share"] = 100 * sum(row.prewrite for row in slow) / total
    result["majority"] = sum(2 * row.prewrite >= row.elapsed for row in slow)
    result["overlap"] = sum(row.prewrite + row.write > row.exchange for row in turns)
    if width is not None:
        # The same offset applies to every turn, including the slowest 1%.
        result["width_us"] = width / 1000
        for label, lower in (
            ("to_read", sum(t.gap for t in slow)),
            ("from_write", sum(t.outside - t.gap - width for t in slow)),
        ):
            result[label + "_lo"] = 100 * lower / total
            result[label + "_hi"] = 100 * (lower + len(slow) * width) / total
        result["early_half"] = sum(2 * t.gap >= t.elapsed for t in slow)
    return result


def replay(lines, *, split=False):
    expected = ((i, kind) for i, group in enumerate(schedule("adaptive"), 1) for kind in group)
    trials = {kind: [] for kind in KINDS}
    for line, key in zip(lines, expected, strict=True):
        i, kind, peers = json.loads(line)
        if type(i) is not int or key != (i, kind):
            raise ValueError("unexpected launch")
        trials[kind].append(summarize(*measured(peers, split=split)))
    return trials


def report(trials):
    print("Medians of per-launch statistics (µs, share in %, counts). Paired change vs midpoint.")
    print(f"{'metric':12}", *(f"{kind:>10}" for kind in KINDS), "    paired   below both")
    for field in trials["stock"][0]:
        series = [[trial[field] for trial in trials[kind]] for kind in KINDS]
        print(f"{field:12}", *(f"{median(values):10.2f}" for values in series), end="")
        if field.endswith(("50", "99")):
            ratios = [2 * c / (a + b) for a, b, c in zip(*series) if a + b]
            wins = sum(c < min(a, b) for a, b, c in zip(*series))
            if len(ratios) == len(series[0]):
                print(f" {100 * (median(ratios) - 1):+9.1f}% {wins:6}/{len(ratios)}", end="")
        print()
    for kind in KINDS:
        data = trials[kind]
        if "width_us" in data[0]:
            widths = [t["width_us"] for t in data]
            print(kind, "width µs", min(widths), "to", max(widths),
                  "before-read share above 50% in", sum(t["to_read_lo"] > 50 for t in data), "launches")
        print(kind, "elapsed p99 µs by round", *(round(t["elapsed99"], 2) for t in data),
              "majority", sum(t["majority"] for t in data), "overlap", sum(t["overlap"] for t in data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--original", action="store_true", help="replay the earlier six-column capture")
    args = parser.parse_args()
    path = args.path or HERE / ("stages.jsonl.gz" if args.original else "split.jsonl.gz")
    with gzip.open(path, "rt") as archive:
        report(replay(archive, split=not args.original))
