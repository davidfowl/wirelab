"""Review bursts, including split send order, then the unchanged eight-place controls."""
from collections import defaultdict
from pathlib import Path
from statistics import median
import sys

from tests.server.admission.handover.clock.replay import ordered
from ..replay import audit, check_run, passed, read, require
from .run import GET, controls, schedule

HERE = Path(__file__).parent


def verify(row, point, builds):
    block, slots, waiting, case, policy = point
    require(row["case"] == case, "changed workload")
    if "error" in row:
        require(tuple(row[k] for k in ("block", "slots", "waiting", "case", "policy")) == point, "wrong failure")
        require("stamps" not in row and row["error"] and builds.setdefault(policy, row["sha256"]) == row["sha256"],
                "bad failure record")
        return row["error"]
    misses = audit(row, (block, slots, waiting, policy), builds)
    if case == "whole":
        require("suffix" not in row and "held_bytes" not in row, "unexpected split")
    else:
        require(row["held_bytes"] == (1 if case == "partial" else len(GET)), "wrong prefix")
        first, second, last = row["stamps"]
        one, two = row["suffix"]
        ordered([last[2], *one, *two, first[2], second[2]])
        require(one[0] < one[1] and two[0] < two[1], "missing suffix")
    return misses


def review(directory):
    builds, failures = {}, []
    groups = defaultdict(list)
    for name in ("bursts", "repeat"):
        if name == "repeat" and not (directory / "repeat.jsonl").exists():
            continue
        for row, point in zip(read(directory / f"{name}.jsonl"), schedule(), strict=True):
            if missed := verify(row, point, builds):
                failures.append((name, point, missed))
            if "error" not in row:
                groups[point[1:]].append(row)
    require(len(set(builds.values())) == 3, "need three executables")
    checked = read(directory / "controls.jsonl")
    for row, point in zip(checked, controls.schedule("direct"), strict=True):
        check_run(row, point, builds)
        if not passed(point[1], row):
            failures.append(("controls", point, row.get("error")))
    return groups, checked, failures


def report(directory):
    groups, checked, failures = review(directory)
    for key, rows in groups.items():
        waiting = key[1]
        worst = [round(max(end - start for start, _, end in r["stamps"]) / 1e6, 2) for r in rows]
        print(key, "worst ms", worst,
              "server µs/arrival", round(median(r["server_ns"] for r in rows) / 1000 / waiting, 2),
              "client ms/trial", round(median(r["client_ns"] for r in rows) / 1e6, 2),
              "PSS after KiB", median(r["pss_kib"][1] for r in rows))
    for row in checked:
        if row["case"] == "cost":
            print("cost", row["block"], sum(row["done"]), "admissions", row["admission"], "lost", row["lost"])
        if row["case"] in ("return", "shift"):
            print(row["case"], row["block"], "waiters ms", [round(w["duration_ms"], 2) for w in row["waves"]])
        if row["case"] == "split":
            print("split", row["block"], row["replies"], "waiter ms", row["waiter_ms"])
    for failure in failures:
        print("FAIL", *failure)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
