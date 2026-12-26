"""Sensitivity to the measured gap on the front connection, within each launch."""
from collections import defaultdict
import json
from statistics import median
import subprocess

from ...handoff.replay import interval
from .replay import HERE, ORDER, check, direction, needed, samples

SCENARIOS = ("observed", "yield", "slower", "faster", "instant")


def shifts(t, wait, short, long):
    gap = t["to_session"]
    if not (0 <= wait <= gap and 0 <= short <= long
            and t["accepted"] + gap == t["session"] <= t["reply"]):
        raise ValueError("impossible session gap")
    return (0, wait, max(0, gap - long), max(0, gap - short), gap)


def block(candidate, controls, cases):
    a, b = (median(t["reply"] for t in ts) for ts in controls)
    short, long = sorted(median(t["to_session"] for t in ts) for ts in controls)
    shifted = []
    achievable = 0
    for t, handoff in candidate:
        part = interval("first", t, handoff)
        wait = 0 if part is None else part[1] - part[0]
        saved = shifts(t, wait, short, long)
        reader = max(0, t["receive"])
        minimum = needed(t["reply"], reader, a, b)
        # No intervention confined to this gap can exceed its full duration.
        possible = minimum is not None and minimum <= t["to_session"]
        achievable += possible
        cases.append(((t["reply"], reader, a, b, t["to_session"]), possible))
        shifted.append([max(reader, t["reply"] - n) for n in saved])
    if len(shifted) != 25:
        raise ValueError("expected 25 launches")
    wins = [direction(median(times), a, b) == "later" for times in zip(*shifted, strict=True)]
    if wins[-1] != (achievable >= 13):
        raise ValueError("different median verdict")
    if not (wins[0] <= wins[1] <= wins[-1] and wins[0] <= wins[2] <= wins[3] <= wins[-1]):
        raise ValueError("intervention outside bounds")
    return wins


def replay(path, *, compare=block):
    rows = list(map(json.loads, path.read_text().splitlines()))
    check(rows)
    groups = defaultdict(list)
    for row, times in samples(rows, ORDER):
        groups[row["queued"], row["reader"]].append((row, times))
    cases, results = [], {}
    for key, group in groups.items():
        blocks = []
        for i in range(0, len(group), 3):
            trio = group[i:i + 3]
            (row, times), = ((r, ts) for r, ts in trio if r["arm"] == "first")
            controls = [ts for r, ts in trio if r["arm"] == "async"]
            blocks.append(compare(zip(times, row["handoff"], strict=True), controls, cases))
        results[key] = tuple(map(sum, zip(*blocks, strict=True)))
    args = [",".join(map(str, values)) for values, _ in cases]
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      HERE / "Cost.lean", *args], text=True, timeout=60)
    if output.splitlines() != [str(result).lower() for _, result in cases]:
        raise ValueError("Lean session bound disagrees")
    return results


if __name__ == "__main__":
    print("series queue reader", *SCENARIOS)
    for name in ("first", "review"):
        for key, result in sorted(replay(HERE.parent / (name + ".jsonl")).items()):
            print(name, *key, *result)
