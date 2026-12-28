"""Locate each wave at its scheduled deadline, retaining clock uncertainty."""
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from bench.scale.active.report import latency_bound
from ...first_fill.paced import report as paced
from ..limit.config import check as configuration
from ..report import require
from . import capture

HERE = Path(__file__).parent
N = capture.PEERS
KINDS = ("ontime", "dispatch", "pending", "entered", "uncertain")


def read(path, root=None):
    with path.open() as log:
        pins = json.loads(next(log))
        rows = list(map(json.loads, log))
    require(set(pins) == set(capture.FILES) and len(set(pins.values())) == len(pins)
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()), "artifacts")
    if root:
        require(pins == capture.artifacts(root), "changed inputs")
    if path == HERE / "trials.jsonl":
        with (HERE.parent / "limit/trials.jsonl").open() as log:
            prior = json.loads(next(log))
        for key in capture.FILES:
            require((pins[key] == prior[key]) == (key != "stock/Probe"), "changed workload or wrong host")
    seen = set()
    for plan, row in zip(capture.schedule(), rows, strict=True):
        require((row["batch"], row["arm"]) == plan, "schedule")
        stamp = tuple(row["wave_ns"])
        require(stamp not in seen, "duplicate trial")
        seen.add(stamp)
    return rows


def bounds(row):
    configuration(row["config"], row["arm"] == "limit")
    require(row["warm"] == row["end"] == row["final"] == N and row["empty"] == 0, "clients")
    require(all(type(x) is int and x > 0 for x in (row["cpu_ns"], row["client_cpu_ns"])), "CPU time")
    require(len(row["peak_waiters"]) == capture.WAVES and
            all(type(x) is int and 0 <= x <= N for x in row["peak_waiters"]), "overlap count")
    low, high = row["counts"]
    require(len(low) == len(high) == 3 and all(type(x) is int for x in low + high)
            and all(0 <= x <= y for x, y in zip(low, high)), "collections")
    latency_bound(row)
    paced.check(row)
    before, ready, go, done, sample, sampled = row["sample_times"]
    require(all(type(x) is int for x in row["sample_times"])
            and before == 0 < ready <= go < done <= sample < sampled, "sampling order")
    lo, hi = 0, done - go - row["wall_ns"]
    require(len(row["progress"]) == capture.WAVES, "wave count")
    for record in row["progress"]:
        require(len(record) == 10 and all(type(t) is int for t in record), "record shape")
        lo, hi = max(lo, record[3]), min(hi, record[4])
    require(lo <= hi, "no common origin")
    return lo, hi


def decisions(row):
    lo, hi = bounds(row)
    for timing, record in zip(paced.timeline(row), row["progress"], strict=True):
        (due, _, release, finish, period), (inherited, _, _) = timing
        end = due + period
        start, sent, entry, left, right, writing, wrote, least, most, checked = record
        require(release <= start <= sent <= finish, "client maxima")
        require(entry - finish <= left <= right <= entry - start, "causal order")
        require(0 <= checked <= wrote <= writing <= N and checked <= least <= most <= writing,
                "deadline counts")
        require((writing == N) == (start <= end) and (wrote == N) == (sent <= end)
                and (least == N) == (entry <= end + lo) and (most == N) == (entry <= end + hi)
                and (checked == N) == (finish <= end), "maxima disagree with counts")
        require((release <= end or writing == 0) and (lo != hi or most == least), "clock consistency")
        # Classify by counts, independently of Lean's timestamp comparisons.
        kind = ("ontime" if checked == N else "dispatch" if writing < N else
                "pending" if most < N else "entered" if least == N else "uncertain")
        yield (lo, hi, end, start, entry, finish), kind, bool(inherited)


def remaining(rows):
    # Starts, write returns, minimum and maximum entries still missing,
    # and replies still unchecked. Entry count bounds reverse on subtraction.
    return tuple(sum(N - record[i] for row in rows for record in row["progress"])
                 for i in (5, 6, 8, 7, 9))


def report(rows):
    paced.verify(rows)
    inputs, expected = [], []
    stats = Counter()
    for row in rows:
        arm = row["arm"]
        lo, hi = bounds(row)
        misses = 0
        for args, kind, inherited in decisions(row):
            inputs.append(" ".join(map(str, args)))
            expected.append(kind)
            if kind != "ontime":
                misses += 1
                stats[arm, inherited, kind] += 1
        print(row["batch"], arm, "origin width ns", hi - lo, "misses", misses)
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Bounds.lean"],
                                     input="\n".join(inputs) + "\n", text=True, timeout=90)
    require(actual.splitlines() == expected, "Lean deadline disagreement")
    print(len(expected), "progress decisions matched Lean")
    print(sum(r["checked"] + r["warm"] + r["final"] for r in rows), "GETs",
          sum(r["cgroup"]["nr_throttled"] for r in rows), "throttled periods")
    records = [x for row in rows for x in row["progress"]]
    print("GETs not yet started / written / entered (min, max) / checked by deadline",
          *remaining(rows))
    print("waves without any write start", sum(x[5] == 0 for x in records))
    for arm in ("stock", "limit"):
        for continued in (False, True):
            print(arm, "continued" if continued else "first",
                  *(f"{k}={stats[arm, continued, k]}" for k in KINDS[1:]))
        selected = [r for r in rows if r["arm"] == arm]
        print(arm, "median server/driver us per GET, scheduled p99 ms",
              *(round(median(r[k] / r["checked"] / 1000 for r in selected), 2)
                for k in ("cpu_ns", "client_cpu_ns")),
              round(median(r["scheduled_us"][1] / 1000 for r in selected), 2))


if __name__ == "__main__":
    report(read(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "trials.jsonl",
                Path(sys.argv[2]) if len(sys.argv) > 2 else None))
