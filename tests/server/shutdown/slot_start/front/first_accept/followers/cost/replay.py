"""How much earlier would receipt have to be to beat both controls?"""
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median
import subprocess

from ..replay import check
from ...measure import direction, ORDER, samples

HERE = Path(__file__).parent
SCENARIOS = ("observed", "registration_ns", "accepted", "reader", "zero")


def needed(reply, reader, a, b):
    cutoff = min(a, b) - abs(a - b)
    return max(0, reply + 1 - cutoff) if reader < cutoff else None


def estimate(candidate, a, b, cases):
    # Positive time is relative to the listener call. A prequeued
    # client can already be waiting for a reply at that point.
    wins = Counter()
    for t in candidate:
        reply, reader = t["reply"], max(0, t["receive"])
        n = needed(reply, reader, a, b)
        cases.append(((reply, reader, a, b), n))
        for stage, saved in (("observed", 0), ("registration_ns", t["registration_ns"]),
                             ("accepted", t["accepted"]), ("reader", reply)):
            wins[stage] += n is not None and n <= saved
    result = {stage: count >= 13 for stage, count in wins.items()}
    result["zero"] = direction(0, a, b) == "later"
    for stage in SCENARIOS[:-1]:
        def shifted(t):
            saved = t.get(stage, 0) if stage != "reader" else t["reply"]
            return max(0, t["receive"], t["reply"] - saved)
        if result[stage] != (direction(median(map(shifted, candidate)), a, b) == "later"):
            raise ValueError("comparison changed")
    return result


def replay(path):
    rows = list(map(json.loads, path.read_text().splitlines()))
    check(rows)
    groups = defaultdict(list)
    for row, times in samples(rows, ORDER):
        groups[row["queued"], row["reader"]].append((row["arm"], times))
    cases, results = [], {}
    for key, group in groups.items():
        counts = Counter()
        for j in range(0, len(group), 3):
            block = group[j:j+3]
            candidate, = (times for arm, times in block if arm == "first")
            a, b = (median(t["reply"] for t in times) for arm, times in block if arm == "async")
            counts.update(estimate(candidate, a, b, cases))
        results[key] = tuple(counts[name] for name in SCENARIOS)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Cost.lean",
                                      *(",".join(map(str, fields)) for fields, _ in cases)],
                                     timeout=60, text=True)
    if output.splitlines() != ["-" if n is None else str(n) for _, n in cases]:
        raise ValueError("Lean minimum disagrees")
    return results


if __name__ == "__main__":
    print("series queue reader", *SCENARIOS)
    for series in ("first", "review"):
        for key, counts in replay(HERE.parent / (series + ".jsonl")).items():
            print(series, *key, *counts)
