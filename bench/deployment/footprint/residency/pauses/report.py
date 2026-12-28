"""Classify GC overlap without assuming a midpoint for the driver's start."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys

from bench.scale.active.report import latency_bound
from ..limit.config import check as configuration
from ..report import require
from ...first_fill.paced import report as paced
from . import capture

HERE = Path(__file__).parent


def overlap(lo, hi, release, finish, start, stop):
    # Offsets that put at least one integer ns of the driver inside the
    # suspension. The same unknown offset applies to both endpoints.
    left = max(lo, start - finish + 1)
    right = min(hi, stop - release - 1)
    if left > right:
        return "never"
    return "always" if (left, right) == (lo, hi) else "maybe"


def checked_window(row):
    events = row["events"]
    require(events["eventsLost"] == 0 and events["ticksPerSecond"] == 10**9, "unusable trace")
    before, ready, go, done, sample, sampled = row["sample_times"]
    left, right = row["calibration"]
    require(all(type(t) is int for t in row["sample_times"] + row["calibration"]), "clock units")
    hi = done - row["wall_ns"]
    require(before == 0 < ready <= go <= hi < done <= sample < sampled < left < right,
            "clock order or impossible origin")
    intervals, starts = events["intervals"], events["starts"]
    require(all(type(a) is type(b) is int and a < b for a, b in intervals)
            and all(x[1] <= y[0] for x, y in zip(intervals, intervals[1:])), "suspension order")
    require(all(type(t) is type(d) is type(reason) is int and d in range(3) for t, d, reason in starts)
            and all(x[0] < y[0] for x, y in zip(starts, starts[1:])), "GC start order")

    # .NET 11 reason 17 is aggressive induced collection. Match both
    # controls to separate complete suspensions on the parent clock.
    forced = [(t, depth) for t, depth, why in starts if why == 17]
    markers = {i for t, depth in forced for i, (a, b) in enumerate(intervals)
               if depth == 2 and left <= a <= t < b <= right}
    require(len(forced) == len(markers) == 2, "calibration")
    require(not any(before <= t < ready or sample <= t < sampled for t, _, _ in starts),
            "collection during counter read")
    for t, _, _ in starts:
        if ready <= t < sample:
            require(any(a <= t < b for a, b in intervals), "missing suspension for collection")
    low, high = row["counts"]
    require(len(low) == len(high) == 3 and all(type(n) is int and n >= 0 for n in low + high), "counters")
    for generation in range(3):
        count = sum(ready <= t < sample and depth >= generation for t, depth, _ in starts)
        require(high[generation] - low[generation] == count, "trace and counters disagree")
    # Exclude only intervals outside *every* possible measured window.
    return go, hi, [(max(0, a), b) for a, b in intervals if b > go and a < done]


def check(row):
    configuration(row["config"], row["arm"] == "limit")
    require(row["warm"] == row["end"] == row["final"] == capture.PEERS and row["empty"] == 0,
            "client count")
    require(len(row["peak_waiters"]) == capture.WAVES and
            all(type(x) is int and 0 <= x <= capture.PEERS for x in row["peak_waiters"]), "overlap count")
    require(row["cpu_ns"] > 0 and row["client_cpu_ns"] > 0, "clocks")
    latency_bound(row)
    paced.check(row)
    return checked_window(row)


def decisions(row, verified, inputs, answers, scheduled=False):
    lo, hi, intervals = verified
    for (due, previous, release, finish, period), (inherited, _, late) in paced.timeline(row):
        result = "never"
        for a, b in intervals:
            case = lo, hi, due if scheduled else release, finish, a, b
            label = overlap(*case)
            inputs.append(" ".join(map(str, case)))
            answers.append(label)
            if label == "always" or result == "never":
                result = label
        kind = ("continued" if inherited else "first") if late else "on time"
        yield kind, result, release >= due + period


def report(path, live=None):
    with path.open() as source:
        pins = json.loads(next(source))
        rows = list(map(json.loads, source))
    require(set(pins) == set(capture.FILES) and len(set(pins.values())) == len(pins)
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()), "artifacts")
    if live:
        require(pins == capture.artifacts(live), "changed input")
    if path == HERE / "trials.jsonl":
        with (HERE.parent / "limit/trials.jsonl").open() as file:
            prior = json.loads(next(file))
        for key in ("client", "stock/jit/Http11.dll"):
            require(pins["build/" + key] == prior[key], "different workload or library")
        require(pins["build/stock/Probe"] != prior["stock/Probe"], "old probe")
    inputs, answers, seen = [], [], set()
    stats = {"stock": Counter(), "limit": Counter()}
    scheduled = Counter()
    for row, plan in zip(rows, capture.schedule(), strict=True):
        require((row["batch"], row["arm"]) == plan, "order")
        stamp = tuple(row["wave_ns"])
        require(stamp not in seen, "replayed waves")
        seen.add(stamp)
        verified = check(row)
        lo, hi, intervals = verified
        result = list(decisions(row, verified, inputs, answers))
        whole = decisions(row, verified, inputs, answers, scheduled=True)
        scheduled.update((kind, label) for kind, label, _ in whole)
        stats[row["arm"]].update((kind, label) for kind, label, _ in result)
        print(*plan, "origin width ns", hi - lo, "intervals", len(intervals),
              "late", sum(k != "on time" for k, _, _ in result),
              "released past target", sum(past for _, _, past in result))
    print("misses despite short span", sum(
        late and finish - release <= period for row in rows
        for (_, _, release, finish, period), (_, _, late) in paced.timeline(row)))
    paced.verify(rows)
    require(bool(inputs), "no suspension coverage")
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Overlap.lean"],
                                     input="\n".join(inputs) + "\n", text=True, timeout=90)
    require(output.splitlines() == answers, "Lean overlap disagreement")
    print(len(inputs), "interval comparisons matched Lean")
    print(sum(row["checked"] + row["warm"] + row["final"] for row in rows), "GETs",
          sum(row["cgroup"]["nr_throttled"] for row in rows), "throttled periods")
    stats["both from due"] = scheduled
    for arm, counts in stats.items():
        for kind in ("first", "continued", "on time"):
            print(arm, kind, "always/maybe/never", *(counts[kind, k] for k in ("always", "maybe", "never")))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "trials.jsonl",
           Path(sys.argv[2]) if len(sys.argv) > 2 else None)
