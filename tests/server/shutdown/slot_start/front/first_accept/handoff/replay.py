"""Keep the front-slot interval paired within each listener launch."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median
import subprocess

from ..measure import ORDER, report, samples


def interval(arm, times, record):
    slot, launcher, before, after, pausing, resumed, accepted = record
    if accepted != times["accepted"]:
        raise ValueError("different acceptance clock")
    if (any(type(n) is not int for n in record) or not 0 <= slot < 128 or launcher <= 0):
        raise ValueError("invalid slot or thread")
    if arm == "async" or slot != 0:
        if any((before, after, pausing, resumed)):
            raise ValueError("unexpected yield")
        return None
    if min(before, after) <= 0 or after == launcher:
        raise ValueError("missing thread or launcher resumed")
    total = times["to_session"]
    if not 0 <= pausing <= resumed <= total:
        raise ValueError("yield outside accept and session")
    if before == launcher and times["accepted"] + pausing > times["published"]:
        raise ValueError("launcher yielded after publication")
    return pausing, resumed, total


def analyze(rows):
    groups = defaultdict(list)
    front = defaultdict(int)
    launchers = {}
    cases, expected = [], []
    for row, times in samples(rows, ORDER):
        for t, record in zip(times, row["handoff"], strict=True):
            if launchers.setdefault(row["run"], record[1]) != record[1]:
                raise ValueError("launcher changed within one process")
            if row["arm"] == "first":
                front[row["queued"], row["reader"]] += 1
            segment = interval(row["arm"], t, record)
            if segment is None:
                continue
            a, b, c = segment
            cases.append(f"{a},{b},{c}")
            most = 2 * (b - a) > c
            expected.append("majority" if most else "other")
            groups[row["queued"], row["reader"]].append(
                (a, b - a, c - b, most, record[1] == record[2]))
    if not cases:
        raise ValueError("no observed yield")
    lean = Path(__file__).with_name("Interval.lean")
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", lean, *cases], text=True)
    if [v for v in result.splitlines() if v in ("majority", "other")] != expected:
        raise ValueError("different per-launch yield decisions")
    return {key: (groups[key], count) for key, count in front.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    path = parser.parse_args().archive
    groups = analyze(map(json.loads, path.read_text().splitlines()))
    report(path)
    print("queued reader total with-yield without-yield majority launcher median before, yield, after in us")
    for key, (rows, total) in sorted(groups.items()):
        print(*key, total, len(rows), total - len(rows), sum(r[3] for r in rows), sum(r[4] for r in rows),
              *(round(median(r[k] for r in rows) / 1000, 2) for k in range(3) if rows))
