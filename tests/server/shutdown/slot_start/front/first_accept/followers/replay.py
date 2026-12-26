"""Check both signals and measure progress relative to the follower broadcast."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median

from ..handoff.replay import analyze
from ..measure import ORDER, report, samples


def release(arm, t, handoff, marks):
    start, end, publish = marks
    if any(type(v) is not int for v in marks) or publish != t["publish"]:
        raise ValueError("different publication")
    if arm == "async":
        if start or end:
            raise ValueError("extra release")
        return None
    if not t["published"] <= start <= end <= t["joined"]:
        raise ValueError("invalid follower publication")
    if handoff[0] and t["attempt"] < start:
        raise ValueError("follower started before release")
    return start, end


def check(rows):
    # Validate original clocks and all yield intervals, including other slots.
    analyze(rows)
    counts, costs = defaultdict(Counter), defaultdict(list)
    for row, times in samples(rows, ORDER):
        if row["serverGC"] is not True:
            raise ValueError("expected server GC")
        key = row["queued"], row["reader"]
        for t, handoff, marks in zip(times, row["handoff"], row["releases"], strict=True):
            pair = release(row["arm"], t, handoff, marks)
            if pair is None:
                continue
            start, end = pair
            c = counts[key]
            c["total"] += 1
            c["zero"] += handoff[0] == 0
            c["resumed"] += handoff[0] == 0 and t["accepted"] + handoff[5] < start
            for name in ("front", "reply", "returned"):
                c[name] += t[name] < start
            costs[key].append((start - t["published"], end - start))
    return counts, costs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    path = parser.parse_args().archive
    counts, costs = check(list(map(json.loads, path.read_text().splitlines())))
    report(path)
    print("queued reader total front-slot-zero | before broadcast: resumed handler reply returned | gap and broadcast us")
    for key, c in sorted(counts.items()):
        print(*key, *(c[k] for k in ("total", "zero", "resumed", "front", "reply", "returned")),
              *(round(median(column) / 1000, 2) for column in zip(*costs[key])))
