"""Check server trees and compare paired reads at the original deadlines."""
from collections import Counter
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..report import factors, native
from .capture import ARMS, HERE, NGINX, PEERS, artifacts, board, placement, require, run, schedule

capacity = native.capacity
BUILDS = (*ARMS, "nginx")


def accounting(row):
    n = 3 if row["arm"] == "nginx" else 1
    require(row["processes"] == n, "server process count")

    def verify(values, total):
        require(len(values) == n and all(type(v) is int and v >= 0 for v in values)
                and sum(values) == total, "server process sum")

    total = row["process_cpu_ns"]
    verify(total, row["total_cpu_ns"])
    accounted = [0] * n
    for g in row["cycles"]:
        verify(g["sockets"], PEERS)
        require(n == 1 or g["sockets"][0] == 0, "nginx master serving requests")
        verify(g["process_cpu_ns"], g["cpu_ns"])
        verify(g["process_close_ns"], g["close_cpu_ns"])
        for i in range(n):
            if g["sockets"][i]:
                require(g["process_cpu_ns"][i] > 0, "missing worker CPU")
            accounted[i] += g["process_cpu_ns"][i] + g["process_close_ns"][i]
    require(all(a <= b for a, b in zip(accounted, total, strict=True)), "worker clock overlap")


def validate(pins, rows):
    for r, plan in zip(rows, schedule(), strict=True):
        require((r["batch"], r["arm"]) == plan, "wrong launch order")
        accounting(r)

    def inputs(files, probe, *, builds):
        require(files.get("nginx") == NGINX, "nginx binary")
        board.validate({k: v for k, v in files.items() if k != "nginx"}, probe, builds=builds)

    # The board validator expects one process. Only the rounding tolerance
    # of the summed Linux PSS counters depends on the number of processes.
    snapshot = factors.snapshot
    key = run.key
    seen, windows = set(), []
    for reference, n in ((False, 1), (True, 3)):
        subset = [r for r in rows if (r["arm"] == "nginx") == reference]

        def jobs(mode, *, arms):
            return ((batch, arm, PEERS) for batch, arm in schedule() if (arm == "nginx") == reference)

        def point(data, peers, processes, *args):
            return snapshot(data, peers, n, *args)

        def binary(arm, probe):
            return arm if arm == "nginx" else key(arm, probe)

        with (placement("one"), patch.object(native.capture, "jobs", jobs),
              patch.object(native.capture, "validate", inputs),
              patch.object(factors, "snapshot", point), patch.object(run, "key", binary)):
            windows.extend(native.validate(pins, subset, arms=ARMS, builds=ARMS[:2], seen=seen))
    return windows


def partition(row):
    # Use the same denominator for all three components. The remainder
    # includes acceptance, warmup, reuse and work outside the timed spans.
    timed = sum(g["cpu_ns"] for g in row["cycles"])
    close = sum(g["close_cpu_ns"] for g in row["cycles"])
    rest = row["total_cpu_ns"] - timed - close
    require(rest >= 0, "overlapping CPU clocks")
    return timed, close, rest


def summarize(rows):
    index = {(r["batch"], r["arm"], "one"): r for r in rows}
    print("medians: idle/open by group/drained MiB, whole server and final server/driver CPU us per GET,",
          "final scheduled p99 ms, late waves, throttles")
    for arm in BUILDS:
        trials = [r for r in rows if r["arm"] == arm]
        values, misses, throttles = factors.samples(trials)
        groups = [g for r in trials for g in r["cycles"]]
        totals = sum((capacity.counts(g) for g in groups), Counter())
        before = sum(p[0] + p[1] for g in groups for p in g["progress"])
        print(arm, round(median(r["idle"]["pss"]["Pss"] for r in trials)/1024, 3),
              *values, misses, throttles)
        print("  first / continued, late GETs, before client write", totals["first"],
              totals["continued"], totals["late"], before)
        print("  final rate GET/s, dispatch and exchange p99 ms",
              round(median(factors.costs(r)["rate"] for r in trials)),
              *(round(median(r["cycles"][-1][k][1] for r in trials)/1000, 3)
                for k in ("dispatch_us", "exchange_us")))
        # Means add up. A sum of medians need not describe any launch.
        cpu = [sum(col) / (1000 * factors.ALL * len(trials))
               for col in zip(*(partition(r) for r in trials), strict=True)]
        print("  mean CPU us per all GETs, timed / close / remainder / total",
              *(round(v, 3) for v in (*cpu, sum(cpu))))
        print("  median final anonymous / file PSS MiB",
              *(round(median(g["end"]["pss"][k] for g in groups[run.GROUPS - 1::run.GROUPS])/1024, 3)
                for k in ("Pss_Anon", "Pss_File")))
    splits = [g["sockets"][1] for r in rows if r["arm"] == "nginx" for g in r["cycles"]]
    print("nginx first worker, min/median/max peers", min(splits), median(splits), max(splits))
    with patch.object(capacity, "ARMS", ARMS):
        decisions = capacity.gates(index, "one")
    factors.parent.first.verify(decisions)
    print(len(decisions), "paired board CPU and PSS decisions matched Lean")
    print("paired change vs nginx %, all / nginx first / nginx last, rounds lower out of six")
    for arm in ARMS:
        # A fixed arrival grid does not guarantee the same achieved rate.
        for batch in capacity.BATCHES:
            a, b = [index[batch, name, "one"] for name in (arm, "nginx")]
            print(arm, batch, "rate vs nginx % by group",
                  *(round(100 * (y["wall_ns"] / x["wall_ns"] - 1), 2)
                    for x, y in zip(a["cycles"], b["cycles"], strict=True)))
        for label in ("end", "empty", "total", "cpu", "rate", "scheduled"):
            pairs = [[factors.costs(index[n, a, "one"])[label] for a in (arm, "nginx")]
                     for n in capacity.BATCHES]
            changes = [100 * (float(a / b) - 1) for a, b in pairs]
            print(arm, label, *(round(median(x), 2) for x in (changes, changes[::2], changes[1::2])),
                  sum(a < b for a, b in pairs))


def report(root):
    pins, rows = factors.read(root / "trials.jsonl")
    previous, _ = factors.read(HERE.parent / "confirm.jsonl")
    require(pins == (dict(previous, nginx=NGINX) if root == HERE else artifacts(root)), "builds")
    windows = validate(pins, rows)
    with placement("one"):
        factors.replay(windows)
    capacity.streaks(windows)
    print(sum(PEERS + g["checked"] + g["final_checked"] for g in windows), "GETs checked")
    summarize(rows)


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
