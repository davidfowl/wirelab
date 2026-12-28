"""Use whole scans to bound published counter movement at scheduled deadlines."""
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from unittest.mock import patch

from .. import report as factors
from .capture import HERE, PEERS, WAVES, require, run

paced = factors.parent.paced
COUNTERS = ("server", "server run", "server wait", "sender", "sender run", "sender wait")


def checked(row):
    scans = row["scans"]
    require(len(scans) >= 2 and scans[0][0] == 0 and scans[0][2:] == [0] * 6, "initial scan")
    for sample in scans:
        require(len(sample) == 8 and all(type(v) is int and v >= 0 for v in sample)
                and sample[0] <= sample[1], "scan format")
    for prev, cur in zip(scans, scans[1:]):
        require(prev[1] <= cur[0] and all(a <= b for a, b in zip(prev[2:], cur[2:])),
                "clock reversal")
    require((scans[-1][2], scans[-1][5]) == (row["cpu_ns"], row["client_cpu_ns"]), "process clocks")
    require(len(row["threads"]) == 2 and all(type(v) is int and v > 0 for t in row["threads"] for v in t)
            and all(n <= min(before, after) for before, after, n in row["threads"]), "matched threads")
    require(all(type(row[k]) is int and row[k] > 0 for k in ("go", "done", "observer_ns")), "clock type")
    lo, hi = row["go"], row["done"] - row["wall_ns"]
    require(scans[0][1] <= lo <= hi < row["done"] <= scans[-1][0], "origin bracket")
    return lo, hi


def bracket(scans, lo, hi, begin, end):
    # The entire scan must fall on the correct side for either origin.
    def before(t):
        return next((s for s in reversed(scans) if s[1] <= t), None)

    def after(t):
        return next((s for s in scans if s[0] >= t), None)

    a, b = before(lo + begin), after(hi + begin)
    c, d = before(lo + end), after(hi + end)
    if a is None or d is None:
        return "open"
    # A single inner scan gives a valid lower bound of zero.
    if b is None or c is None or (b is not c and b[1] > c[0]):
        return "gap"
    return a, b, c, d


def decisions(row, inputs, answers):
    lo, hi = checked(row)
    for timing, progress in zip(paced.timeline(row), row["progress"], strict=True):
        (due, _, _, _, period), (carry, _, late) = timing
        kind = ("continued" if carry else "first") if late else ("recovered" if carry else "prompt")
        result = bracket(row["scans"], lo, hi, due, due + period)
        if isinstance(result, str):
            yield kind, PEERS - progress[4], result
            continue
        a, b, c, d = result
        # Last possible time at a, first at b, last at c and first at d.
        # Any actual sample instants satisfy the same enclosing inequalities.
        times = lo, hi, due, due + period, a[1], b[0], c[1], d[0]
        bounds = []
        for values in zip(a[2:], b[2:], c[2:], d[2:], strict=True):
            lower, upper = values[2] - values[1], values[3] - values[0]
            inputs.append(" ".join(map(str, (*times, *values))))
            answers.append(f"{lower} {upper}")
            bounds.append((lower, upper))
        yield kind, PEERS - progress[4], bounds


def load(path, build=None):
    pins, trials = factors.read(path)
    if build:
        require(pins == run.artifacts(build), "changed build")
    original, controls = factors.read(HERE.parent / "confirm.jsonl")
    if path == HERE / "trials.jsonl":
        require(pins == original, "different binaries")
    # Use only the 1,000-sender half of the original order and validation.
    jobs = [job for job in run.jobs("confirm") if job[2] == PEERS]
    seen = {tuple(g["wave_ns"]) for t in controls for g in t["cycles"]}
    with patch.object(run, "jobs", return_value=jobs):
        rows = factors.validate(pins, trials, False, seen, confirm=True)
    for row, trial in zip(rows, (t for t in trials for _ in t["cycles"]), strict=True):
        row["arm"] = trial["arm"]
    return rows, controls


def calibration(path):
    # Repeat the runnable-clock positive control independently of its saved verdict.
    evidence = json.loads(path.read_text())
    solo, pair = evidence["solo"], evidence["pair"]
    require(len(solo["tasks"]) == 1 and len(pair["tasks"]) == 2, "calibration shape")
    for part in (solo, pair):
        require(part["wall_ns"] > 0 and all(t["run_ns"] > 0 and t["wait_ns"] >= 0
                                          for t in part["tasks"]), "calibration clocks")
    baseline = solo["tasks"][0]["wait_ns"] / solo["wall_ns"]
    require(evidence["passed"] is True and all(t["slices"] > 0 and
            t["wait_ns"] / pair["wall_ns"] >= baseline + .10 for t in pair["tasks"]),
            "no runnable wait signal")


def conservative(bounds):
    # A missing outer endpoint supplies no finite upper bound.
    return [(0, float("inf"))] * len(COUNTERS) if isinstance(bounds, str) else bounds


def compare(observation, prompt):
    # Componentwise medians enclose the median true movement. A shared origin
    # can tighten these bounds but cannot reverse disjoint intervals.
    for (lo, hi), controls in zip(observation, zip(*prompt), strict=True):
        lower, upper = zip(*controls)
        yield "above" if lo > median(upper) else "below" if hi < median(lower) else "overlap"


def summary(rows, controls):
    inputs, answers = [], []
    classes, missed, missing = Counter(), Counter(), Counter()
    ranges = defaultdict(list)
    comparisons = Counter()
    single = Counter()
    for row in rows:
        arm = row["arm"]
        waves = list(decisions(row, inputs, answers))
        prompt = [conservative(b) for k, _, b in waves if k == "prompt"]
        for i, (kind, count, bounds) in enumerate(waves, 1):
            classes[arm, kind] += 1
            missed[arm, kind] += count
            if isinstance(bounds, str):
                missing[kind, bounds] += 1
            elif all(lo == 0 for lo, _ in bounds):
                single[kind] += 1
            ranges[kind].append(conservative(bounds))
            if kind == "first" and prompt:
                for name, verdict in zip(COUNTERS, compare(conservative(bounds), prompt), strict=True):
                    comparisons[name, verdict] += 1
            if kind == "first":
                print(row["batch"], row["server"], "wave", i, "late", count,
                      bounds if isinstance(bounds, str) else
                      [(round(a / 1e6, 3), round(b / 1e6, 3)) for a, b in bounds])
    require(bool(inputs), "no observations")
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Window.lean"],
                                     input="\n".join(inputs) + "\n", text=True, timeout=120)
    require(output.splitlines() == answers, "Lean counter disagreement")
    print(len(answers), "counter pairs matched Lean")
    for arm in ("stock", "library2", "repeat"):
        old = [g for t in controls if t["arm"] == arm for g in t["cycles"] if g["senders"] == PEERS]
        print(arm, "previous late waves", sum(late for g in old for _, (_, _, late) in paced.timeline(g)),
              "first / continued and GETs", *(c[arm, k] for c in (classes, missed) for k in ("first", "continued")))
    print("missing", dict(missing), "all lower bounds zero", dict(single))
    for name in COUNTERS:
        print(name, "vs prompt median above/below/overlap",
              *(comparisons[name, k] for k in ("above", "below", "overlap")))
    for kind, observations in ranges.items():
        print(kind, len(observations), "median movement bounds ms")
        for name, pairs in zip(COUNTERS, zip(*observations), strict=True):
            print(name, *(round(median(col) / 1e6, 3) for col in zip(*pairs)))
    print("GETs", sum(g["checked"] + PEERS + g["final_checked"] for g in rows),
          "throttled periods", sum(g["cgroup"]["nr_throttled"] for g in rows))
    print("max origin width ms", max((hi - lo) / 1e6 for lo, hi in map(checked, rows)),
          "max scan gap ms", max((b[0] - a[1]) / 1e6 for r in rows
                                 for a, b in zip(r["scans"], r["scans"][1:])))
    print("median sampler CPU ms", median(g["observer_ns"] for g in rows) / 1e6)
    for i, name in enumerate(("server", "sender")):
        fractions = [r["scans"][-1][3 + 3*i] / r["scans"][-1][2 + 3*i] for r in rows]
        print(name, "stable thread / process CPU min median max", min(fractions), median(fractions), max(fractions))


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE / "trials.jsonl"
    calibration(path.with_name("calibration.json"))
    groups, old = load(path, Path(sys.argv[2]).resolve() if len(sys.argv) > 1 else None)
    factors.replay(groups)
    summary(groups, old)
