"""Validate all launches before summarizing the Native AOT comparison."""
import argparse
from fractions import Fraction
from pathlib import Path
import re
from statistics import median
from unittest.mock import patch

from bench.csharp.idle_buffers.capacity.run import MEASURE
from bench.scale.active import report as active
from bench.scale.idle.report import require
from bench.deployment.heap.sustained.receive.report import records
from ..report import prompts
from .run import COHORTS, NAMES, SIZE, WAVES, orders

HERE = Path(__file__).parent
PHASES = {"first": (1,), "later": tuple(range(2, COHORTS + 1)), "all": tuple(range(1, COHORTS + 1))}
ROUNDS = range(1, len(list(orders())) + 1)


def read(trials, idle):
    ids, busy, quiet = {}, {}, {}
    launches = [(i, n) for i, order in enumerate(orders(), 1) for n in order]

    def build(row, i, name):
        require((row["round"], row["server"]) == (i, name), "wrong order")
        keys = [row[k] for k in ("client", "app", "library", "build_id")]
        require(all(re.fullmatch("[0-9a-f]{64}", k) for k in keys[:3])
                and re.fullmatch("[0-9a-f]{40}", keys[3]), "invalid identity")
        require(ids.setdefault(name, keys) == keys, "changed build")

    schedule = ((i, n, c) for i, n in launches for c in PHASES["all"])
    with patch.object(active, "WAVES", WAVES):
        for row, (i, name, c) in zip(trials, schedule, strict=True):
            build(row, i, name)
            require(row["cohort"] == c and row["clients"] == SIZE and row["status"] == "ok"
                    and row["closed_kib"] > 0, "incomplete cohort")
            active.check(row)
            busy[i, name, c] = row
    for row, (i, name) in zip(idle, launches, strict=True):
        build(row, i, name)
        require(row["checked"] == 2 * SIZE and all(type(row[k]) is int and row[k] > 0
                for k in ("ready_kib", "cold_kib", "warm_kib")), "incomplete quiet sample")
        quiet[i, name] = row
    require(ids["stock"] == ids["repeat"] and ids["stock"][0] == ids["split"][0] and
            all(x != y for x, y in zip(ids["stock"][1:], ids["split"][1:])), "unmatched controls")
    return busy, quiet


def paired(rows, cohorts, key):
    # Each arm has the same number of checked replies. Compare totals within
    # the round first, keeping all cohorts of one process together.
    def total(i, n):
        return sum(rows[i, n, c][key] for c in cohorts)

    ratios, repeats = [], []
    for i in ROUNDS:
        a, b, r = (total(i, n) for n in NAMES)
        ratios.append(Fraction(2 * b, a + r))
        repeats.append(Fraction(r, a))
    return ratios, repeats


def grade(ratio):
    return "lower" if 10 * ratio <= 9 else "higher" if 10 * ratio >= 11 else "tie"


def response(samples):
    rows = prompts(samples)
    ids = {}
    for (_, _, name), row in rows.items():
        key = row["build_id"]
        require(re.fullmatch("[0-9a-f]{40}", key) and ids.setdefault(name, key) == key, "probe symbols")
    require(ids["stock"] == ids["repeat"] != ids["split"] and
            rows[1, 3, "stock"]["app"] != rows[1, 3, "split"]["app"], "wrong native probe")
    return rows


def response_summary(rows):
    print(sum(int(r["requests"]) for r in rows.values()), "timed four-sender replies")
    print("size arm CPU-us/GET B/GET PSS-MiB p99-us GET/s Gen0 Gen2")
    for size in sorted({k[1] for k in rows}):
        for name in NAMES:
            group = [r for (_, s, n), r in rows.items() if (s, n) == (size, name)]
            values = [(r["cpu_ns"] / (1000 * MEASURE), r["allocated"] / MEASURE, r["pss_kib"] / 1024,
                       float(r["p99_us"]), MEASURE * 1e9 / int(r["wall_ns"]), r["gen0"], r["gen2"])
                      for r in group]
            print(size, name, *(round(median(col), 2) for col in zip(*values)))
        for metric in ("allocated", "cpu_ns"):
            ratios = [2 * rows[i, size, "split"][metric] /
                      (rows[i, size, "stock"][metric] + rows[i, size, "repeat"][metric])
                      for i in range(1, 4)]
            print(metric, "paired", *(f"{v-1:+.2%}" for v in ratios))


def summary(rows, quiet):
    print(sum(r["checked"] for r in rows.values()), "timed GETs,",
          sum(r["checked"] for r in quiet.values()), "quiet checks")
    print("PSS MiB ready / first wait / between GETs")
    for name in NAMES:
        print(name, *(round(median(quiet[i, name][k] for i in ROUNDS) / 1024, 3)
                      for k in ("ready_kib", "cold_kib", "warm_kib")))
    print("PSS MiB while all peers are open at the end of each cohort")
    for c in PHASES["all"]:
        print(c, *(round(median(rows[i, n, c]["end_kib"] for i in ROUNDS) / 1024, 3) for n in NAMES))
    for phase, cohorts in PHASES.items():
        print(phase, "GET/s CPU-us/GET release-p99-ms dispatch-p99-ms exchange-p99-ms peak-MiB end-MiB closed-MiB")
        for name in NAMES:
            group = [rows[i, name, c] for i in ROUNDS for c in cohorts]
            cols = list(zip(*(active.metrics(r) for r in group)))
            cpu = sum(r["cpu_ns"] for r in group) / sum(r["checked"] for r in group) / 1000
            print(name, round(median(cols[0])), round(cpu, 3),
                  *(round(median(cols[j]), 3) for j in (3, 4, 5, 8, 9)),
                  round(median(r["closed_kib"] for r in group) / 1024, 3))
        for key in ("cpu_ns", "end_kib"):
            ratios, repeats = paired(rows, cohorts, key)
            print(key, "paired", *(f"{float(v)-1:+.2%}" for v in ratios),
                  "median", f"{float(median(ratios))-1:+.2%}", "lower in", sum(x < 1 for x in ratios))
            print(key, "repeat / stock", *(f"{float(v)-1:+.2%}" for v in repeats))
            if key == "cpu_ns":
                print("CPU comparison", grade(median(ratios)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", nargs="?", type=Path, default=HERE)
    work = parser.parse_args().work
    summary(*read(records(work / "trials.jsonl"), records(work / "idle.jsonl")))
    response_summary(response(records(work / "prompt.jsonl")))
