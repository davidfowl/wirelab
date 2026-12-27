"""Replay the matched lifecycle samples and keep the two stock launches separate."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
from unittest.mock import patch

from bench.scale.active import report as active
from bench.scale.idle.report import require
from .run import COHORTS, NAMES, SIZE, WAVES, orders, schedule

HERE = Path(__file__).parent


def read(trials, idle):
    ids = {}
    rows = {}
    with patch.object(active, "WAVES", WAVES):
        for sample, key in zip(trials, schedule(), strict=True):
            name = key[1]
            require((sample["round"], sample["server"], sample["cohort"]) == key, "wrong schedule")
            require(sample["status"] == "ok" and sample["clients"] == SIZE and sample["closed_kib"] > 0,
                    "incomplete cohort")
            active.check(sample)
            identity = tuple(sample[k] for k in ("library", "app", "client"))
            require(all(re.fullmatch("[0-9a-f]{64}", v) for v in identity), "invalid fingerprint")
            require(ids.setdefault(name, identity) == identity, "changed build")
            rows[key] = sample
    require(ids["stock"] == ids["repeat"] and ids["lazy"][0] != ids["stock"][0]
            and ids["lazy"][2] == ids["stock"][2], "mismatched controls")
    quiet = {}
    for sample, (number, name, _) in zip(idle, (k for k in schedule() if k[2] == 1), strict=True):
        require((sample["round"], sample["server"]) == (number, name)
                and sample["library"] == ids[name][0], "wrong idle control")
        require(sample["checked"] == 2 * SIZE and min(sample[k] for k in
                ("ready_kib", "cold_kib", "warm_kib")) > 0, "incomplete idle sample")
        quiet[number, name] = sample
    return rows, quiet


def report(rows, quiet):
    print(sum(row["checked"] for row in rows.values()), "timed GETs")
    print("PSS MiB at ready, first wait, second wait")
    for name in NAMES:
        print(name, *(round(median(r[k] for (_, n), r in quiet.items() if n == name) / 1024, 2)
                      for k in ("ready_kib", "cold_kib", "warm_kib")))
    for group, cohorts in (("all", range(1, COHORTS + 1)), ("first", [1]), ("later", range(2, COHORTS + 1))):
        print(group, "GET/s CPU-us/GET release-p99-ms dispatch-p99-ms exchange-p99-ms end-MiB closed-MiB")
        for name in NAMES:
            samples = [r for (_, n, c), r in rows.items() if n == name and c in cohorts]
            cols = list(zip(*(active.metrics(r) for r in samples)))
            print(name, *(round(median(cols[i]), 2) for i in (0, 1, 3, 4, 5, 9)),
                  round(median(r["closed_kib"] for r in samples) / 1024, 2))
        costs = {}
        for name in NAMES:
            samples = [r for (_, n, c), r in rows.items() if n == name and c in cohorts]
            costs[name] = sum(r["cpu_ns"] for r in samples) / sum(r["checked"] for r in samples) / 1000
        relative = 2 * costs["lazy"] / (costs["stock"] + costs["repeat"])
        print("total CPU us/GET", {n: round(v, 3) for n, v in costs.items()}, "delta", f"{relative-1:+.1%}")
        for metric in ("cpu_ns", "end_kib"):
            ratios = []
            for number, _ in enumerate(orders(), 1):
                totals = {n: sum(rows[number, n, c][metric] for c in cohorts) for n in NAMES}
                ratios.append(2 * totals["lazy"] / (totals["stock"] + totals["repeat"]))
            print(metric, "vs paired control mean", [round(v, 3) for v in ratios])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    base = parser.parse_args().folder
    with (base / "trials.jsonl").open() as trials, (base / "idle.jsonl").open() as idle:
        report(*read(map(json.loads, trials), map(json.loads, idle)))
