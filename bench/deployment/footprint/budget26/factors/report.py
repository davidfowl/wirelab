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


def validate(pins, rows, probe, seen, *, confirm=False):
    inputs.validate(pins)
    windows = []
    mode = "confirm" if confirm else "probe" if probe else "trials"
    for row, (batch, expected, lanes) in zip(rows, run.jobs(mode), strict=True):
        arm = row["arm"]
        require((row["batch"], arm) == (batch, expected) and "failed" not in row, "order")
        require(row["binary"] == pins[run.key(arm, probe)], "wrong executable")
        budget = "0x300000" if arm == "stock3" else "0x200000" if arm.endswith("2") else None
        expected_setting = {"DOTNET_GCGen0MaxBudget": budget} if budget else {}
        require(row["settings"] == expected_setting, "collector setting")
        require(len(row["cycles"]) == run.GROUPS and row["quiet_ns"] >= 250_000_000, "group count or drain")
        idle = snapshot(row["idle"], 0, 1, probe)
        previous = idle
        for i, g in enumerate(row["cycles"], 1):
            require(g["final_checked"] == run.PEERS and g["senders"] == lanes and g["checked"] == TIMED
                    and max(g["peak_waiters"]) <= lanes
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
            windows.append(dict(g, batch=row["batch"], server=f"{mode} {arm} group {i}"))
        require(type(row["total_cpu_ns"]) is int and row["total_cpu_ns"] >=
                sum(g["cpu_ns"] for g in row["cycles"]), "whole run CPU")
        empty = snapshot(row["empty"], 0, 1, probe, previous)
        if probe:
            # The probe validator uses this key only to select the GC settings.
            policy = {"0x300000": "combined3", "0x200000": "two", None: "stock"}[budget]
            parent.budget.validate_probe(dict(config=row["config"], arm=policy,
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


def costs(row, index=-1):
    g = row["cycles"][index]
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


def samples(launches):
    cycles = [r["cycles"] for r in launches]
    cols = list(zip(*cycles, strict=True))
    values = [median(g["end"]["pss"]["Pss"] for g in col) / 1024 for col in cols]
    values.extend([median(costs(r)["empty"] for r in launches) / 1024,
                   median(r["total_cpu_ns"] for r in launches) / ALL / 1000,
                   *(median(g[key] for g in cols[-1]) / TIMED / 1000 for key in ("cpu_ns", "client_cpu_ns")),
                   median(g["scheduled_us"][1] for g in cols[-1]) / 1000])
    misses = [sum(v[4] < run.PEERS for g in col for v in g["progress"]) for col in cols]
    throttled = sum(g["cgroup"]["nr_throttled"] for seq in cycles for g in seq)
    return [round(x, 3) for x in values], misses, throttled


def summarize(rows):
    print("arm, 3 end MiB, empty MiB, whole CPU us/GET, last server/client us/GET, last scheduled p99 ms,",
          "late waves by group, throttled periods, probe B/GET by group")
    for arm in (*run.ARMS, "repeat"):
        launches = [rows[n, arm] for n in range(1, 5)]
        values, misses, throttled = samples(launches)
        allocation = [] if arm == "repeat" else [
            round((g["end"]["gc"]["allocated"] - g["warm"]["gc"]["allocated"]) / TIMED, 1)
            for g in rows[0, arm]["cycles"]]
        print(arm, *values, misses, throttled, allocation)
    print("Stock spread % (largest difference divided by mean)")
    for name in ("cpu", "total", "scheduled"):
        pairs = [[costs(rows[n, arm])[name] for arm in ("stock", "repeat")] for n in range(1, 5)]
        print(name, round(max(200 * abs(a-b) / (a+b) for a, b in pairs), 2))
    print("Paired median change %, * marks failure")
    for arm in run.ARMS[1:]:
        groups = [[costs(rows[n, a]) for a in ("stock", arm, "repeat")] for n in range(1, 5)]
        print(arm, *(f"{k} {float(change)*100:+.3f}{'' if ok else '*'}"
                     for k, (change, ok) in compare(groups).items()))


def replay(windows):
    with patch.object(run.pace.clocks, "WAVES", run.WAVES), patch.object(parent.first, "WAVES", run.WAVES):
        parent.paced.verify(windows)
        parent.vigil(windows)


def confirm(root):
    pins, original = read(root / "trials.jsonl")
    other, trials = read(root / "confirm.jsonl")
    require(pins == other, "confirmation builds")
    seen = {tuple(g["wave_ns"]) for row in original for g in row["cycles"]}
    windows = validate(pins, trials, False, seen, confirm=True)
    replay(windows)
    rows = {(r["cycles"][0]["senders"], r["batch"], r["arm"]): r for r in trials}
    groups = []
    for lanes in (4, run.PEERS):
        arms = ("stock", "library2", "repeat")
        pairs = [[rows[lanes, n, arm] for arm in arms] for n in range(1, 7)]
        print("confirm", lanes, "senders. End MiB by group, empty MiB, whole CPU us/GET, final",
              "server/client us/GET, scheduled p99 ms, late waves by group, throttled periods")
        for arm, launches in zip(arms, zip(*pairs, strict=True)):
            values, misses, throttled = samples(launches)
            print(arm, *values, misses, throttled)
        for i in range(run.GROUPS):
            data = [[costs(row, i) for row in triple] for triple in pairs]
            print("group", i + 1, *(f"{k} {float(v)*100:+.3f}{'' if passed else '*'}"
                                    for k, (v, passed) in compare(data).items()))
            for clock, memory in (("cpu", "end"), ("total", "empty")):
                groups.append([[r[clock] for r in triple] + [r[memory] for r in triple] for triple in data])
        for metric in ("cpu", "total", "scheduled"):
            print(metric, "max control gap %", round(max(
                200 * abs(a[metric]-b[metric])/(a[metric]+b[metric]) for a, _, b in data), 2))
        print("final decision", all(passed for _, passed in compare(data).values()))
    parent.first.verify(groups)


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE
    rows, windows = load(root)
    replay(windows)
    summarize(rows)
    contrast(rows)
    confirm(root)
