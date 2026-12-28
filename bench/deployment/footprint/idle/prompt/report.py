"""Replay affinity-checked 1 KiB GETs. Keep paired and pooled CPU decisions separate."""
import argparse
from fractions import Fraction
from pathlib import Path
import re
from statistics import median
from unittest.mock import patch

from ...budget26.paced.report import vigil
from ...conserve import report as gates
from ...first_fill.writer.reconnect import report as turnover
from ...first_fill.writer.reconnect.idle import report as paired
from .run import ARMS, artifacts, distinct_builds, driver, files, harness, schedule

HERE = Path(__file__).parent
PEERS = harness.PEERS
TIMED = PEERS * harness.waves(1)
ALL = PEERS * harness.GETS
require = turnover.require

# Pinned from the measured binaries, separate from the recording header.
ARCHIVE = {
    "client": "faa4984e268f42e7359cb030f74878f5a669ed122fbf8bb98a00ede257708bda",
    "copy/Store": "489c48b243add999a6960600f7a2bdce03a009300872730bdc0345abd9b5e213",
    "direct/Probe": "0c9ec1cca2c4c6162e6e76206d1e930e079a31a50dc4a6c4bf01aacd1df77f30",
    "direct/Store": "489c48b243add999a6960600f7a2bdce03a009300872730bdc0345abd9b5e213",
    "direct/jit/Http11.dll": "a8b32b22adfe6f47e8475abe8c31abe480276c831444f00fdbb9a1760f64829b",
    "nginx": "a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140",
    "shipping/Probe": "e1ee6dce16aa56c340acf2e90c8d74730fa32cac9bfa7648909f01ce5d3d8f81",
    "shipping/Store": "5b741d5566d38e13a20ccb1e01600d607e75bca5b524f75ac39650374345dd3a",
    "shipping/jit/Http11.dll": "9ed905f5d8888d3ab823f108304a499e0f38774744234f4ba201d2a658f82f6a"
}


def check(pins, rows, folder=None, *, same_library=False):
    require(set(pins) == files() and all(re.fullmatch("[a-f0-9]{64}", v) for v in pins.values())
            and distinct_builds(pins, same_library), "artifact identities")
    if folder:
        require(pins == artifacts(folder), "binary changed")
    else:
        require(pins == ARCHIVE, "archived build changed")
        archive, _ = turnover.base.read(HERE.parents[1] / "budget26/paced/trials.jsonl")
        require(pins["nginx"] == archive["nginx"], "nginx reference changed")

    seen = set()
    with (harness.sizing(1), patch.object(turnover.base, "CYCLES", 1),
          patch.object(turnover.base.active, "WAVES", harness.waves(1))):
        for row, key in zip(rows, schedule(), strict=True):
            _, arm = key
            require((row["batch"], row["server"]) == key and "failed" not in row, "launch order")
            require(row["binary"] == pins[driver.key(arm)] and
                    row["processes"] == (5 if arm == "nginx" else 1), "host")
            require((row["groups"], row["senders"], row["waves_per_group"]) ==
                    (1, PEERS, harness.waves(1)), "workload")
            turnover.base.launch(row, seen)
            turnover.prior.checkpoints(row)
            group = row["cycles"][0]
            require(type(group["group_cpu_ns"]) is int and group["group_cpu_ns"] >= group["cpu_ns"],
                    "whole CPU")
            require(group["warm"]["peers"] + group["checked"] + group["final_checked"] == ALL,
                    "request count")


def aggregate(records):
    # Each row contains raw nanoseconds, with equal work in all three columns.
    a, c, b = (sum(row[i] for row in records) for i in range(3))
    return Fraction(2 * c, a + b)


def compare(rows):
    with patch.object(paired, "ARMS", ARMS):
        return list(paired.compare(rows, 1))


def memory(row):
    group = row["cycles"][0]
    return [p["pss"]["Pss"] for p in (row["idle"], group["end"], group["quiet"], group["empty"])]


def reference_wins(rows):
    launches = {(r["batch"], r["server"]): memory(r) for r in rows}
    return {phase: sum(launches[n, "shipping"][i] < launches[n, "nginx"][i] for n in range(1, 7))
            for i, phase in enumerate(("ready", "end", "quiet", "empty"))}


def targets(comparisons, wins):
    # Keep original paired gates separate from the older total CPU check
    # and the two nginx comparisons. No averages across different workloads.
    results = {}
    for name, records in zip(("paced", "whole"), comparisons, strict=True):
        cpu, memory_gate = gates.decision(records)
        results[f"{name} paired CPU"] = cpu
        results[f"{name} total CPU"] = aggregate(records) <= 1
        results[f"{name} PSS vs both controls"] = memory_gate
    for phase in ("ready", "end"):
        results[f"{phase} PSS vs nginx"] = wins[phase] == 6
    return results


def report(folder=None):
    pins, rows = turnover.base.read((folder or HERE) / "trials.jsonl")
    check(pins, rows, folder)
    return evaluate(rows)


def evaluate(rows):
    turnover.verify(rows)
    vigil([dict(r["cycles"][0], batch=r["batch"], server=r["server"], senders=r["senders"]) for r in rows])
    comparisons = compare(rows)
    gates.verify(comparisons)
    for name, records in zip(("paced", "whole"), comparisons, strict=True):
        ratio = aggregate(records)
        print(name, "CPU total change %", round(float(ratio - 1) * 100, 2), "no increase", ratio <= 1)

    print("server, PSS MiB ready/end/quiet/empty, pooled us/GET paced/whole, client us/GET,",
          "GET/s, p99 ms dispatch/exchange/scheduled, late/short/longest/inherited %, throttled periods")
    for arm in (*ARMS, "nginx"):
        launches = [row for row in rows if row["server"] == arm]
        groups = [r["cycles"][0] for r in launches]
        pss = [median(col) / 1024 for col in zip(*map(memory, launches), strict=True)]
        cpu = [sum(g[k] for g in groups) / len(groups) / count / 1000 for k, count in
               (("cpu_ns", TIMED), ("group_cpu_ns", ALL), ("client_cpu_ns", TIMED))]
        rate = median(TIMED * 1e9 / g["wall_ns"] for g in groups)
        p99 = [median(g[k][1] for g in groups) / 1000 for k in ("dispatch_us", "exchange_us", "scheduled_us")]
        print(arm, *(round(x, 3) for x in [*pss, *cpu, rate, *p99]), *turnover.base.paced.delays(groups),
              sum(g["cgroup"]["nr_throttled"] for g in groups))
        print("late by batch", [turnover.base.paced.clocks.check(g) for g in groups])

    print("shipping vs nginx, end PSS difference KiB by batch")
    end = {(r["batch"], r["server"]): r["cycles"][0]["end"]["pss"] for r in rows}
    for category in ("Pss", "Pss_Anon", "Pss_File", "Pss_Shmem"):
        differences = [end[n, "shipping"][category] - end[n, "nginx"][category] for n in range(1, 7)]
        print(category, differences, "median", median(differences))
    wins = reference_wins(rows)
    for phase, count in wins.items():
        print(phase, "shipping below nginx", count, "of 6")

    print("probe, batch, allocated B/timed GET, managed MiB after collection with peers / empty")
    for row in rows:
        if row["server"].endswith("-probe"):
            g = row["cycles"][0]
            allocated = g["end"]["gc"]["allocated"] - g["warm"]["gc"]["allocated"]
            print(row["server"], row["batch"], round(allocated / TIMED, 2),
                  *(round(g[k]["gc"]["used"] / 2**20, 3) for k in ("collected", "empty_collected")))

    results = targets(comparisons, wins)
    for name, passed in results.items():
        print("PASS" if passed else "MISS", name)
    return all(results.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", help="also verify local executables")
    parser.add_argument("--require-targets", action="store_true", help="exit 1 on any cost target miss")
    args = parser.parse_args()
    if not report(args.folder) and args.require_targets:
        raise SystemExit(1)
