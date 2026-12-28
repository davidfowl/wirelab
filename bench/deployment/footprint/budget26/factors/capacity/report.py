"""Replay placement, first misses, paired differences and unchanged release gates."""
from collections import Counter
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from statistics import median
import subprocess
import sys
from unittest.mock import patch

from .. import report as factors
from .capture import ARMS, HERE, MODES, PEERS, placement, require, run, schedule

paced = factors.parent.paced
BATCHES = range(1, 7)


def validate(pins, trials, seen):
    for row, expected in zip(trials, schedule(), strict=True):
        require((row["batch"], row["arm"], row["mode"]) == expected, "order")
        require(row["processors"] == 3 and row["gomaxprocs"] == MODES[expected[2]][1],
                "processor count")
    jobs = [job for job in run.jobs("confirm") if job[2] == PEERS]
    windows = {}
    for mode in MODES:
        subset = [row for row in trials if row["mode"] == mode]
        with placement(mode), patch.object(run, "jobs", return_value=jobs):
            windows[mode] = factors.validate(pins, subset, False, seen, confirm=True)
    return windows


def load(path, root=None):
    pins, trials = factors.read(path)
    previous, controls = factors.read(HERE.parent / "confirm.jsonl")
    if path == HERE / "trials.jsonl":
        require(pins == previous, "archived builds")
    if root:
        require(pins == run.artifacts(root), "changed builds")
    seen = {tuple(g["wave_ns"]) for r in controls for g in r["cycles"]}
    windows = validate(pins, trials, seen)
    return {(r["batch"], r["arm"], r["mode"]): r for r in trials}, windows


def counts(group):
    result = Counter()
    for (_, _, release, finish, period), (carry, _, late) in paced.timeline(group):
        if late:
            result["continued" if carry else "first"] += 1
            result["short"] += finish - release <= period
    result["late"] = sum(PEERS - p[4] for p in group["progress"])
    result["unreleased"] = sum(p[0] for p in group["progress"])
    return result


def streaks(groups):
    lines, answers = [], []
    for g in groups:
        # Send absolute finish times. Lean derives the grid from the period alone.
        period = g["interval_ns"]
        finishes = [i * period + lag + span for i, (lag, span) in
                    enumerate(zip(g["release_lag_ns"], g["wave_ns"], strict=True))]
        lines.append(" ".join(map(str, [period, *finishes])))
        c = counts(g)
        answers.append(f'{c["first"]} {c["continued"]}')
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Streaks.lean"],
                                     input="\n".join(lines) + "\n", text=True, timeout=90)
    require(output.splitlines() == answers, "miss streaks")
    print(len(lines), "group counts matched Lean")


def metrics(trial):
    result = Counter()
    for group in trial["cycles"]:
        result.update(counts(group))
    last = trial["cycles"][-1]
    for key in ("dispatch", "exchange", "scheduled"):
        result[key] = round(last[key + "_us"][1] * 100)
    for key in ("cpu_ns", "client_cpu_ns"):
        result[key] = last[key]
    return result


def pairs(rows, left, right, arms):
    changes = Counter()
    relative = {key: [] for key in ("dispatch", "exchange", "scheduled", "cpu_ns", "client_cpu_ns")}
    for batch in BATCHES:
        for arm in arms:
            a, b = [metrics(rows[batch, arm, m]) for m in (left, right)]
            delta = b["first"] - a["first"]
            changes["fewer" if delta < 0 else "more" if delta > 0 else "same"] += 1
            changes["first"] += delta
            for key in relative:
                relative[key].append(Fraction(b[key] - a[key], a[key]))
    return changes, {key: round(float(median(values)) * 100, 2) for key, values in relative.items()}


def gates(rows, mode):
    groups = []
    for i in range(run.GROUPS):
        data = [[factors.costs(rows[n, arm, mode], i) for arm in ARMS] for n in BATCHES]
        print(mode, "group", i + 1, "candidate change %, * failed",
              *(f"{k} {float(change)*100:+.2f}{'' if passed else '*'}"
                for k, (change, passed) in factors.compare(data).items()))
        for clock, memory in (("cpu", "end"), ("total", "empty")):
            groups.append([[r[clock] for r in triple] + [r[memory] for r in triple] for triple in data])
    for key in ("cpu", "total", "scheduled"):
        print(mode, key, "last group maximum control difference %",
              round(max(200 * abs(a[key] - b[key]) / (a[key] + b[key]) for a, _, b in data), 2))
    print(mode, "final group passes", all(passed for _, passed in factors.compare(data).values()))
    return groups


def report(rows, windows):
    groups, checks = [], []
    for mode, subset in windows.items():
        totals = sum((counts(g) for g in subset), Counter())
        print(mode, "all first / continued / late GETs / unreleased / short misses",
              *(totals[k] for k in ("first", "continued", "late", "unreleased", "short")))
        with placement(mode):
            factors.replay(subset)
        groups.extend(subset)
        for arm in ARMS:
            trials = [rows[n, arm, mode] for n in BATCHES]
            values, misses, throttled = factors.samples(trials)
            totals = sum((metrics(r) for r in trials), Counter())
            require(totals["first"] + totals["continued"] == sum(misses), "miss counts")
            print(mode, arm, "first, continued, short, late GETs, unreleased",
                  *(totals[k] for k in ("first", "continued", "short", "late", "unreleased")))
            if totals["late"]:
                worst = max((lag + span - g["interval_ns"], r["batch"], j, i, p)
                            for r in trials for j, g in enumerate(r["cycles"], 1)
                            for i, (lag, span, p) in enumerate(zip(g["release_lag_ns"], g["wave_ns"],
                                                                 g["progress"], strict=True), 1))
                print("largest overrun ns, batch/group/wave and partition", *worst)
            print("3 open and empty MiB, whole and last server and last driver us/GET, scheduled p99 ms",
                  *values, "misses by group", misses, "throttled periods", throttled)
            print("last dispatch and exchange p99 ms",
                  *(round(median(metrics(t)[k] for t in trials) / 100000, 3)
                    for k in ("dispatch", "exchange")))
        checks.extend(gates(rows, mode))
    streaks(groups)
    factors.parent.first.verify(checks)
    print(len(checks), "paired CPU and memory decisions matched Lean")
    print("GETs", sum(g["checked"] + PEERS + g["final_checked"] for g in groups),
          "timed", sum(g["checked"] for g in groups),
          "throttled periods", sum(g["cgroup"]["nr_throttled"] for g in groups))
    for left, right in combinations(MODES, 2):
        for arms in ((ARMS[0], ARMS[2]), (ARMS[1],), ARMS):
            changes, relative = pairs(rows, left, right, arms)
            print(left, "to", right, arms, "first miss change, fewer/equal/more",
                  *(changes[k] for k in ("first", "fewer", "same", "more")), "paired median %", relative)


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE / "trials.jsonl"
    report(*load(path, Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None))
