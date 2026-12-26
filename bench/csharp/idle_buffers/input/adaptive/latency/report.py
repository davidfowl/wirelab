"""Replay checked request pairs without subtracting unrelated percentiles."""
import argparse
import gzip
import json
from pathlib import Path
from statistics import median

from ....capacity.run import MEASURE, PEERS, WARM, builds
from ...burst import schedule

HERE = Path(__file__).parent
KINDS = builds("adaptive")


def measured(peers, counts=(WARM, MEASURE, PEERS)):
    if len(peers) != counts[2]:
        raise ValueError("wrong peer count")
    seen = [0, 0, 0]
    turns = []
    for group in peers:
        phases = []
        for row in group:
            if len(row) != 6 or any(type(t) is not int or t < 0 for t in row):
                raise ValueError("invalid stamp")
            phase, setup, exchange, head, reply, write = row
            if phase > 2 or exchange == 0 or head + reply > exchange:
                raise ValueError("invalid phase or nested span")
            phases.append(phase)
            seen[phase] += 1
            if phase == 1:
                turns.append((setup + exchange, setup, exchange, head, reply, head + reply,
                              exchange - head - reply, write))
        if phases != sorted(phases) or set(phases) != {0, 1, 2} or phases.count(2) != 1:
            raise ValueError("missing, repeated or unordered socket phase")
    if tuple(seen) != counts:
        raise ValueError("incomplete trial")
    return turns


def percentile(values, percent):
    return sorted(values)[(len(values) - 1) * percent // 100]


def summarize(turns):
    fields = ("elapsed", "setup", "exchange", "head", "reply", "prewrite", "outside", "write")
    result = {}
    for name, times in zip(fields, zip(*turns, strict=True), strict=True):
        for p in (50, 99):
            result[f"{name}{p}"] = percentile(times, p) / 1000
    slow = sorted(turns, key=lambda row: -row[0])[:len(turns) // 100]
    result["share"] = 100 * sum(row[5] for row in slow) / sum(row[0] for row in slow)
    result["majority"] = sum(2 * row[5] >= row[0] for row in slow)
    result["overlap"] = sum(row[5] + row[7] > row[2] for row in turns)
    return result


def replay(lines):
    expected = ((i, kind) for i, group in enumerate(schedule("adaptive"), 1) for kind in group)
    trials = {kind: [] for kind in KINDS}
    for line, key in zip(lines, expected, strict=True):
        i, kind, peers = json.loads(line)
        if type(i) is not int or key != (i, kind):
            raise ValueError("unexpected launch")
        trials[kind].append(summarize(measured(peers)))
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
        print(kind, "elapsed p99 µs by round", *(round(t["elapsed99"], 2) for t in data),
              "majority", sum(t["majority"] for t in data), "overlap", sum(t["overlap"] for t in data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=HERE / "stages.jsonl.gz")
    with gzip.open(parser.parse_args().path, "rt") as archive:
        report(replay(archive))
