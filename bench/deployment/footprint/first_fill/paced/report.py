"""Recompute the original gates and compare wave timing with a fixed target."""
from itertools import chain
from pathlib import Path
from statistics import median
import subprocess
import sys

from .. import report as baseline
from . import clocks, run

HERE = Path(__file__).parent
ARMS = (*baseline.ARMS, "nginx")


def check(row):
    if (row["server_cpus"] != sorted(run.SERVER) or row["driver_cpus"] != sorted(run.DRIVER)
            or row["interval_ns"] != clocks.INTERVAL_NS):
        raise ValueError("affinity or pace changed")
    shared = row["cgroup"]
    if (set(shared) != {"nr_throttled", "nr_periods", "throttled_usec"}
            or any(type(v) is not int or v < 0 for v in shared.values())):
        raise ValueError("shared CPU counters")
    return clocks.check(row)


def timeline(row):
    period = clocks.INTERVAL_NS
    previous = 0
    for i, (lag, span) in enumerate(zip(row["release_lag_ns"], row["wave_ns"], strict=True)):
        due = i * period
        gate = due + lag
        finish = gate + span
        inherited = max(0, previous - due)
        remaining = lag - inherited
        yield (due, previous, gate, finish, period), (inherited, remaining, lag + span > period)
        previous = finish


def verify(rows, *, validate=check):
    inputs, expected = [], []
    for row in rows:
        misses = validate(row)
        for times, (inherited, remaining, late) in timeline(row):
            inputs.append(" ".join(map(str, times)))
            expected.append(f"{inherited} {remaining} {str(late).lower()}")
            misses -= late
        if misses:
            raise ValueError("miss count")
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Waves.lean"],
                                     text=True, input="\n".join(inputs) + "\n", timeout=90)
    if actual.splitlines() != expected:
        raise ValueError("Lean and Python disagreed on wave timing")
    print(len(inputs), "wave decisions matched Lean")


def delays(launches):
    misses = short = longest = total = inherited = 0
    for row in launches:
        streak = 0
        for (_, _, gate, finish, period), (before, rest, late) in timeline(row):
            inherited += before
            total += before + rest
            misses += late
            short += late and finish - gate <= period
            streak = streak + 1 if late else 0
            longest = max(longest, streak)
    return misses, short, longest, round(100 * inherited / total, 2) if total else 0


def report(folder):
    rows, probes = baseline.captures(folder, nginx=True)
    verify(chain(rows.values(), probes.values()))
    baseline.compare(rows, probes)
    for lanes in (4, baseline.PEERS):
        print("senders", lanes, "idle/warm/end/anon MiB, server/client µs/GET, GET/s,",
              "p99 ms dispatch/exchange/release/scheduled, late, late despite short span,",
              "longest streak, inherited % of lag, shared throttled periods")
        for arm in ARMS:
            launches = [rows[n, lanes, arm] for n in range(1, 7)]
            cols = [baseline.metrics(r) + [r["scheduled_us"][1]/1000] for r in launches]
            print(arm, *(round(median(v), 2) for v in zip(*cols)), *delays(launches),
                  sum(r["cgroup"]["nr_throttled"] for r in launches))
            print("  misses by launch", [clocks.check(r) for r in launches],
                  "waves at full sender overlap", sum(r["peak_waiters"].count(lanes) for r in launches))
            if arm == "nginx":
                continue
            refs = [rows[n, lanes, "nginx"] for n in range(1, 7)]
            print(arm, "below nginx idle/end/growth/CPU", *(sum(get(r) < get(ref)
                  for r, ref in zip(launches, refs)) for get in (
                      lambda r: r["idle"]["Pss"], lambda r: r["end"]["Pss"],
                      lambda r: r["end"]["Pss"] - r["idle"]["Pss"], lambda r: r["cpu_ns"])))
        scheduled = [[rows[n, lanes, arm]["scheduled_us"][1] for arm in baseline.ARMS] for n in range(1, 7)]
        print("scheduled p99 paired %", round(100 * median(2*c/(a+b) - 1 for a, c, b in scheduled), 2))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
