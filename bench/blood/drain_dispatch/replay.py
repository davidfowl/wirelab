"""Replay each schedule and preserve failures even on the untouched rearm arm."""
import gzip
import json
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..drain_clock import replay as prior
from ..drain_clock.replay import MS, controls, gap, qualify, queue, require, reuse, rows, run
from . import capture, writers

HERE = Path(__file__).parent
PINS = {
    "rearm": "3e50aa86a35e2069184d847b79fe1964d284abb032128cfd2e6760856861f219",
    "dispatch": "021e7424e024039bc34f5e5e433f6c7c701b90ed56443233313507794075512e",
    "group": "4ab5ed8214c4d56471c1f8607c0892d37b7f8092fe40d5e658be24e372da6e24",
    "ack": "da742ae9d61cdbf5b3bed7565287eeebcf967acb089f292ba2186b442b51bfc2",
}


def evaluate(row, case, parallel):
    arm, delay, close = case
    require((row["arm"], row["delay"], row["sha256"]) == (arm, delay, PINS[arm]), "listener or phase")
    require(all(len(row[k]) == 8 for k in ("requests", "returns", "newcomers", "originals")), "count")
    if parallel:
        require("close" not in row and not close, "independent held writers only")
        passed = writers.check(row)
        replies = [r[-1] if r[-1] is not None else r[3] for r in row["returns"]]
        flags = [r[4] for r in row["returns"]]
        reused = sum(r[-1] == "ok" for r in row["newcomers"])
    else:
        require(row["close"] is close and row["events"] == [], "client mode")
        require(len(row["pss"]) == 2 and min(*row["pss"], row["server_ns"], row["client_ns"]) > 0,
                "missing cost")
        passed = prior.compressed.check(row, (arm, delay), PINS[arm])
        replies = [r[2] for r in row["returns"]]
        flags = [r[3] for r in row["returns"]]
        reused = row["newcomers"].count("ok")
    attempts = [r[1] for r in row["returns"]]
    targets = [r[0] for r in row["returns"]]
    if not parallel:
        targets[4] += delay*MS
    arrival = [c-a for a, _, c in row["requests"]]
    owner = [c-a for c, a in zip(replies, attempts, strict=True)]
    lateness = [a-t for a, t in zip(attempts, targets, strict=True)]
    require(all(type(v) is bool for v in flags), "announcement type")
    require(passed == (all(flags) and max(arrival + owner) < run.WINDOW and reused == 8), "verdict")
    return dict(passed=passed, announced=sum(flags), reused=reused, arrival=arrival,
                owner=owner, dispatch=lateness)


def summarize(case, trials):
    print(case, len(trials), "bursts", sum(t["announced"] for t in trials), "announcements",
          sum(t["reused"] for t in trials), "reused",
          sum(t >= run.WINDOW for sample in trials for t in sample["arrival"]), "late arrivals",
          "max arrival, owner, client launch lag ms",
          *(round(max(t for sample in trials for t in sample[k])/MS, 2)
            for k in ("arrival", "owner", "dispatch")))


def bursts(folder, arm, schedules):
    groups, costs, failed = {}, {}, []
    for name, order, parallel in schedules:
        if parallel:
            cases = [(a, d, False) for a, d in writers.schedules(order, arm)]
        else:
            with patch.object(capture, "ARM", arm):
                cases = capture.cases(order)
        for row, case in zip(rows(folder / (name + ".jsonl")), cases, strict=True):
            result = evaluate(row, case, parallel)
            key = ("independent" if parallel else "serial", case[0], case[2])
            groups.setdefault(key, []).append(result)
            if not parallel:
                costs.setdefault(key, []).append(row)
            if not result["passed"]:
                failed.append((arm, name, *case))
    for key, group in groups.items():
        summarize(key, group)
        if key in costs:
            data = costs[key]
            print("median server/client CPU ms, PSS KiB before/after",
                  *(round(median(r[k] for r in data)/MS, 2) for k in ("server_ns", "client_ns")),
                  *(median(r["pss"][i] for r in data) for i in (0, 1)))
    return failed


def check_controls(path, arm):
    problems = []
    digest = PINS[arm]
    controls.replay(rows(path/"controls.jsonl"), digest)
    for row, protected in zip(rows(path/"gap.jsonl"), (False, True), strict=True):
        require(row["sha256"] == digest and row["protected"] is protected and "scans" not in row, "gap")
        gap.check(row, protected)
    with gzip.open(path/"paused.jsonl.gz", "rt") as stream:
        for row, wake in zip(map(json.loads, stream), (True, False), strict=True):
            require(row["sha256"] == digest and row["arm"] == arm and row["at_wake"] is wake, "pause")
            reuse.observed(row, [], paused=True)
            if not row["passed"]:
                problems.append((arm, "pause", wake))
    with patch.dict(queue.PINS, PINS), patch.object(qualify, "PAIR", arm):
        for mode in (("matrix",) if arm == "dispatch" else ("matrix", "back")):
            for row, point in zip(rows(path/(mode+".jsonl")), qualify.points(mode == "back"), strict=True):
                issues = queue.check(row, point)
                if issues:
                    problems.append((arm, mode, point, issues))
    return problems


def replay(folder=HERE):
    failed = []
    for arm in ("dispatch", "group", "ack"):
        path = folder / arm
        print("Comparison", arm)
        plans = [("first", "first", False), ("reverse", "reverse", False)]
        if arm == "dispatch":
            plans.append(("writers", "initial", True))
        else:
            plans += [("writers", "first", True), ("writers_reverse", "reverse", True)]
        failed.extend(bursts(path, arm, plans))
        failed.extend(check_controls(path, arm))
        if arm == "ack":
            print("Isolated repeat")
            failed.extend(bursts(path, arm, [("isolated_first", "first", True),
                                             ("isolated_reverse", "reverse", True)]))
    return failed


if __name__ == "__main__":
    problems = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for case in problems:
        print("FAIL", *case)
    sys.exit(int(bool(problems)))
