"""Replay the #294 request checks before comparing duplicate processes."""
import gzip
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from bench.scale.requests.report import metrics
from bench.scale.kestrel.dated.report import gates
from .run import plan, require, check, ARMS, CASES_USED, DRIVER

HERE = Path(__file__).resolve().parent
RULE = HERE.parents[1] / "scale/kestrel/fields/replies/Separation.lean"


def read(folder, name):
    with gzip.open(folder / (name + ".jsonl.gz"), "rt") as file:
        return list(map(json.loads, file))


def replay(timing, allocated, calls):
    builds = timing[0]["ids"]
    require(set(builds) == {"stock", "first", "client", "Store.runtimeconfig.json", "Store.dll",
                            "Store.deps.json"} and builds["client"] == DRIVER and
            builds["first"] != builds["stock"] and all(re.fullmatch("[0-9a-f]{64}", h)
                                                    for h in builds.values()), "build")
    seen, records = set(), {}
    for group, rows in [("timing", timing), ("allocated", allocated), ("calls", calls)]:
        expected = (k for k in plan() if group == "timing" or
                    k[0] == 1 and (group == "allocated" or k[2] == 1))
        for key, row in zip(expected, rows, strict=True):
            require((row["index"], row["case"], row["copy"], row["arm"]) == key, "order")
            require(row["ids"] == builds and row["watch"] >= 2, "binary or watcher")
            require(row["status"] == "ok", "failed trial")
            check(row)
            client = row["client"]
            require(client["cpu_ns"] == sum(client["groups_ns"].values()) + client["residual_ns"] > 0
                    and client["matched"] > 0 and min(client["wait_ns"].values()) >= 0, "client")
            sample = row["wall_ns"], row["cpu_ns"], client["cpu_ns"]
            require(sample not in seen, "duplicate")
            seen.add(sample)
            require(("allocated" in row) == (group == "allocated") and
                    ("calls" in row) == (group == "calls"), "mixed instrumentation")
            if group == "allocated":
                require(row["allocated"] > 0, "allocation")
            elif group == "calls":
                require(row["calls"]["recvfrom"][0] >= 80 and
                        all(0 <= e <= n for n, e in row["calls"].values()), "trace")
            else:
                records[key] = row
    return records


def report(table, allocated, calls):
    args, answers = [], []
    for case in CASES_USED:
        for arm in ARMS:
            def match(row):
                return row["case"] == case and row["arm"] == arm
            rows = [r for r in table.values() if match(r)]
            ms = list(map(metrics, rows))
            print(case, arm, {k: round(median(s[k] for s in ms), 2) for k in ms[0]},
                  "client µs", round(median(r["client"]["cpu_ns"] for r in rows) / 80000, 2),
                  "wait µs", round(median(sum(r["client"]["wait_ns"].values()) for r in rows) / 80000, 2),
                  "B/GET", [r["allocated"] / 80 for r in allocated if match(r)],
                  "recvfrom", [r["calls"]["recvfrom"] for r in calls if match(r)])
        wins, lower, changes = 0, 0, []
        for trial in range(1, 7):
            a, b = [[table[trial, case, i, arm]["cpu_ns"] for i in (1, 2)] for arm in ARMS]
            changes.extend(100 * (y / x - 1) for x, y in zip(a, b, strict=True))
            lower += max(b) < min(a)
            wins += gates(b, a)
            args.append(",".join(map(str, b + a)))
            answers.append(str(gates(b, a)).lower())
        print("CPU lower", lower, "gate", wins, "paired %", [round(f(changes), 2)
                                                           for f in (min, median, max)])
    out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", RULE, *args], text=True, timeout=90)
    require(out.splitlines() == answers, "Lean disagreement")


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    data = [read(path, k) for k in ("timing", "allocated", "calls")]
    report(replay(*data), *data[1:])
