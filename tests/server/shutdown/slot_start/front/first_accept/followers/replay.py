"""Check both signals and measure progress relative to the follower broadcast."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median
import subprocess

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


def check_handlers(cases):
    # Earliest is the minimum of this first serve on slot zero and any
    # other handler. A one-GET launch also has first == last via cycle().
    if not cases:
        return
    lean = Path(__file__).with_name("Front.lean")
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", lean,
                                      *(",".join(map(str, c)) for c in cases)], text=True)
    answers = [v for v in output.splitlines() if v in ("possible", "impossible")]
    expected = ["possible" if first == front or start <= first < front else "impossible"
                for first, front, start in cases]
    if answers != expected:
        raise ValueError("Lean disagrees on handler order")
    if "impossible" in answers:
        raise ValueError("handler before either group could enter")


def check(rows):
    # Validate original clocks and all yield intervals, including other slots.
    analyze(rows)
    cases = []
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
            if handoff[0] == 0:
                cases.append((t["first"], t["front"], start))
            c = counts[key]
            c["total"] += 1
            c["zero"] += handoff[0] == 0
            c["resumed"] += handoff[0] == 0 and t["accepted"] + handoff[5] < start
            for name in ("front", "reply", "returned"):
                c[name] += t[name] < start
            costs[key].append((start - t["published"], end - start))
    check_handlers(cases)
    return counts, costs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    path = parser.parse_args().archive
    data = list(map(json.loads, path.read_text().splitlines()))
    counts, costs = check(data)
    report(path)
    print("queued reader arm | median client CPU ms per launch | receive after write start | total")
    clients = defaultdict(list)
    late = Counter()
    for row, times in samples(data, ORDER):
        group = row["queued"], row["reader"], row["arm"]
        clients[group].append(row["clientCpuNs"] / row["cycles"] / 1e6)
        late[group] += sum(t["receive"] > t["write"] for t in times)
    for group, cpu in sorted(clients.items()):
        print(*group, round(median(cpu), 3), late[group], len(cpu) * 25)
    print("queued reader total front-slot-zero | before broadcast: resumed handler reply returned | gap and broadcast us")
    for key, c in sorted(counts.items()):
        print(*key, *(c[k] for k in ("total", "zero", "resumed", "front", "reply", "returned")),
              *(round(median(column) / 1000, 2) for column in zip(*costs[key])))
