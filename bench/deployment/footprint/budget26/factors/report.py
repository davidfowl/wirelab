"""Replay the paced checks and allocate the difference over all six change orders."""
from fractions import Fraction
from itertools import permutations
from pathlib import Path
from statistics import mean, median
import subprocess
import sys
from unittest.mock import patch

from ..paced import report as parent
from ...first_fill.paced.retained.report import active, read, require, snapshot
from . import inputs, run

HERE = Path(__file__).parent
TIMED = run.WAVES * run.PEERS
ALL = (run.WAVES + 2) * run.PEERS * run.GROUPS


def validate(pins, rows, probe, seen):
    inputs.validate(pins)
    windows = []
    for row, job in zip(rows, run.schedule(probe), strict=True):
        arm = row["arm"]
        require((row["batch"], arm) == job and "failed" not in row, "order")
        require(row["binary"] == pins[run.key(arm, probe)], "wrong executable")
        capped = arm.endswith("2")
        require(row["settings"] == ({"DOTNET_GCGen0MaxBudget": "0x200000"} if capped else {}),
                "collector setting")
        require(len(row["cycles"]) == run.GROUPS and row["quiet_ns"] >= 250_000_000, "group count or drain")
        idle = snapshot(row["idle"], 0, 1, probe)
        previous = idle
        for i, g in enumerate(row["cycles"], 1):
            require(g["final_checked"] == g["senders"] == run.PEERS and g["checked"] == TIMED
                    and type(g["client_cpu_ns"]) is int and g["client_cpu_ns"] > 0, "workload")
            require(not {"quiet", "collected", "quiet_ns"} & g.keys(), "unexpected group pause")
            warm = snapshot(g["warm"], run.PEERS, 1, probe, previous)
            end = snapshot(g["end"], run.PEERS, 1, probe, warm)
            previous = snapshot(g["drained"], 0, 1, probe, end)
            if probe:
                require(end["allocated"] > warm["allocated"], "probe allocation")
            with patch.object(active, "WAVES", run.WAVES), patch.object(run.pace.clocks, "WAVES", run.WAVES):
                active.check(dict(g, clients=run.PEERS, server=arm, status="ok", samples_kib=[],
                                  idle_kib=row["idle"]["pss"]["Pss"], warm_kib=g["warm"]["pss"]["Pss"],
                                  end_kib=g["end"]["pss"]["Pss"]))
                parent.progress(g)
            times = tuple(g["wave_ns"])
            require(times not in seen, "duplicate wave series")
            seen.add(times)
            windows.append(dict(g, batch=row["batch"], server=f"{arm} group {i}"))
        require(type(row["total_cpu_ns"]) is int and row["total_cpu_ns"] >=
                sum(g["cpu_ns"] for g in row["cycles"]), "whole run CPU")
        empty = snapshot(row["empty"], 0, 1, probe, previous)
        if probe:
            parent.budget.validate_probe(dict(config=row["config"], arm="two" if capped else "stock",
                                              before=idle, after=empty))
        else:
            require(row["config"] is None, "instrumented timing")
    return windows


def load(root):
    pins, trials = read(root / "trials.jsonl")
    other, probes = read(root / "probe.jsonl")
    require(other == pins, "different builds")
    if root != HERE:
        require(pins == inputs.artifacts(root), "changed files")
    else:
        previous, _ = read(parent.HERE / "trials.jsonl")
        require(all(pins[k] == h for k, h in previous.items() if k != "nginx"), "paced reference")
    seen = set()
    windows = validate(pins, trials, False, seen) + validate(pins, probes, True, seen)
    return {(r["batch"], r["arm"]): r for r in trials + probes}, windows


def costs(row):
    g = row["cycles"][-1]
    return dict(end=g["end"]["pss"]["Pss"], empty=row["empty"]["pss"]["Pss"],
                total=row["total_cpu_ns"], cpu=g["cpu_ns"], rate=Fraction(TIMED * 10**9, g["wall_ns"]),
                p50=round(g["release_us"][0] * 100), p99=round(g["release_us"][1] * 100),
                exchange=round(g["exchange_us"][1] * 100), scheduled=round(g["scheduled_us"][1] * 100))


def compare(groups):
    verdicts = {}
    for name in groups[0][0]:
        triples = [[r[name] for r in group] for group in groups]
        change = median(parent.changes(triples))
        if name in ("end", "empty"):
            passed = all(c < min(a, b) for a, c, b in triples)
        else:
            passed = change >= 0 if name == "rate" else change <= 0
        verdicts[name] = change, passed
    return verdicts


def contributions(values):
    # Compute the six numerators by traversing the cube. Lean independently
    # enumerates the orders and proves that every path has the same total.
    result = [0, 0, 0]
    for path in permutations(range(3)):
        point = 0
        for i in path:
            other = point | (4 >> i)
            result[i] += values[other] - values[point]
            point = other
    require(sum(result) == 6 * (values[-1] - values[0]), "contrast sum")
    return result


def contrast(rows):
    cases = []
    for label, scale, get in (
        ("Final open MiB", 1024, lambda r: costs(r)["end"]),
        ("Empty MiB", 1024, lambda r: costs(r)["empty"]),
        ("Whole run us/GET", ALL * 1000, lambda r: costs(r)["total"]),
        ("Scheduled p99 ms", 100000, lambda r: costs(r)["scheduled"]),
    ):
        # Double every cost and use the sum of identical stock replicates
        # for the origin. This keeps the Lean inputs integral.
        points = []
        for batch in range(1, 5):
            v = [2 * get(rows[batch, a]) for a in run.ARMS]
            v[0] = get(rows[batch, "stock"]) + get(rows[batch, "repeat"])
            cases.append(v)
            points.append([x / (12 * scale) for x in contributions(v)])
        print(label, "mean app/library/budget", *(round(mean(col), 3) for col in zip(*points)),
              "by round", [[round(x, 3) for x in p] for p in points])
    source = "".join(" ".join(map(str, v)) + "\n" for v in cases)
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Contrast.lean"],
                                     text=True, input=source, timeout=90)
    require([list(map(int, line.split())) for line in result.splitlines()] ==
            [contributions(v) for v in cases], "Lean contrast disagreement")
    print(len(cases), "contrasts matched Lean")


def summarize(rows):
    print("arm, 3 end MiB, empty MiB, whole CPU us/GET, last server/client us/GET, last scheduled p99 ms,",
          "late waves by group, throttled periods, probe B/GET by group")
    for arm in (*run.ARMS, "repeat"):
        launches = [rows[n, arm] for n in range(1, 5)]
        cycles = [r["cycles"] for r in launches]
        cols = list(zip(*cycles, strict=True))
        values = [median(g["end"]["pss"]["Pss"] for g in col) / 1024 for col in cols]
        values.extend([median(costs(r)["empty"] for r in launches) / 1024,
                       median(r["total_cpu_ns"] for r in launches) / ALL / 1000,
                       *(median(g[key] for g in cols[-1]) / TIMED / 1000 for key in ("cpu_ns", "client_cpu_ns")),
                       median(g["scheduled_us"][1] for g in cols[-1]) / 1000])
        misses = [sum(v[4] < run.PEERS for g in col for v in g["progress"]) for col in cols]
        throttled = sum(g["cgroup"]["nr_throttled"] for seq in cycles for g in seq)
        allocation = [] if arm == "repeat" else [
            round((g["end"]["gc"]["allocated"] - g["warm"]["gc"]["allocated"]) / TIMED, 1)
            for g in rows[0, arm]["cycles"]]
        print(arm, *(round(x, 3) for x in values), misses, throttled, allocation)
    print("Stock spread % (largest difference divided by mean)")
    for name in ("cpu", "total", "scheduled"):
        pairs = [[costs(rows[n, arm])[name] for arm in ("stock", "repeat")] for n in range(1, 5)]
        print(name, round(max(200 * abs(a-b) / (a+b) for a, b in pairs), 2))
    print("Paired median change %, * marks failure")
    for arm in run.ARMS[1:]:
        groups = [[costs(rows[n, a]) for a in ("stock", arm, "repeat")] for n in range(1, 5)]
        print(arm, *(f"{k} {float(change)*100:+.3f}{'' if ok else '*'}"
                     for k, (change, ok) in compare(groups).items()))


if __name__ == "__main__":
    rows, windows = load(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
    with patch.object(run.pace.clocks, "WAVES", run.WAVES), patch.object(parent.first, "WAVES", run.WAVES):
        parent.paced.verify(windows)
        parent.vigil(windows)
    summarize(rows)
    contrast(rows)
