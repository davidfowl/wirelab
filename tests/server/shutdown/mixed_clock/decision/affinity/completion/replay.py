"""Reconcile writer lease markers with the original decisions and verdicts."""
import argparse
import json
from pathlib import Path
import subprocess

from ....replay import ordered, require
from ...replay import PENDING, controls
from ..replay import replay as affinity
from .capture import FIELDS


def publication(row, key):
    writer = row["writers"][int(key) - 1]
    d = row["decision" if key == "2" else "third"]
    trace = row["completion"][key]
    require(trace.keys() == set(FIELDS) and all(type(n) is int for n in trace.values()), "lease fields")
    require(trace["atExit"] == PENDING, "completed inside SendAsync")
    require(trace["atDispose"] in (PENDING, d["final"]), "cleanup result changed")
    check = d["checked"] or writer["returning"]
    if d["passed"]:
        ordered(check, trace["resetStart"], trace["resetEnd"], trace["clearing"])
    else:
        require(trace["resetStart"] == trace["resetEnd"] == 0, "reset on failed write")
    ordered(check, trace["clearing"], trace["outside"], trace["sampled"], writer["observed"])
    # The waiter can resume as soon as the drain is signalled, even
    # before the trace outside the writer lock. Do not order those marks.
    ordered(trace["clearing"], trace["disposing"], trace["disposed"], row["lines"][4][1])
    if key in row["reads"]:
        ordered(trace["disposed"], row["reads"][key]["eof"])

    # Publication.window in Publication.lean. Status is sampled once
    # somewhere in each interval. No other clock is needed here.
    lo, hi = trace["sampled"], writer["observed"]
    for start, end, status in ((d["start"], d["end"], d["status"]),
                               (trace["disposing"], trace["disposed"], trace["atDispose"])):
        if status == PENDING:
            lo = max(lo, start)
        else:
            hi = min(hi, end)
    if key == "2" and row["hold"] == "lease":
        ordered(trace["sampled"], d["released"])
        ordered(trace["disposed"], row["received"])
        require(trace["atDispose"] == PENDING, "wrong forced cleanup")
        lo = max(lo, d["acknowledged"])
    require(lo <= hi, "no possible publication time")
    return lo, hi


def check(row):
    require(type(row["gc"]) is int and row["gc"] == 1, "wrong collector")
    require(row["completion"].keys() == {"2", "3"}, "missing writer")
    return {key: publication(row, key) for key in ("2", "3")}


def replay(data, forced=False):
    if forced:
        controls(data)
        rows = data
    else:
        affinity(data)
        rows = data[:-1]
    windows = [check(row) for row in rows]
    arguments, expected = [], []
    for row, pair in zip(rows, windows, strict=True):
        for key, (lo, hi) in pair.items():
            d = row["decision" if key == "2" else "third"]
            t = row["completion"][key]
            exit_mark = max(t["sampled"], d["acknowledged"])
            sample = (exit_mark, row["writers"][int(key)-1]["observed"],
                      d["start"], d["end"], d["status"],
                      t["disposing"], t["disposed"], t["atDispose"])
            arguments.append(",".join(map(str, sample)))
            expected.append(f"{lo} {hi}")
    result = subprocess.run(["lean", "-DwarningAsError=true", "--run",
                             Path(__file__).with_name("Publication.lean"), *arguments],
                            text=True, capture_output=True, check=True, timeout=60)
    require(result.stdout.splitlines() == expected, "Lean window disagrees")
    return windows


def show(rows, windows):
    print("stop phase writer | check to adapter | before reset | reset | to outside | to adapter | publication width | reader wait (ms) | status at cleanup")
    for i, (row, bounds) in enumerate(zip(rows, windows)):
        for key, (lo, hi) in bounds.items():
            d = row["decision" if key == "2" else "third"]
            writer = row["writers"][int(key)-1]
            trace = row["completion"][key]
            points = [d["checked"], trace["resetStart"], trace["resetEnd"],
                      trace["outside"], writer["observed"]]
            times = [round((b - a) / 1e6, 4) for a, b in zip(points, points[1:])] if d["passed"] else ["-"] * 4
            total = round((points[-1] - points[0]) / 1e6, 4) if d["passed"] else "-"
            wait = "-"
            if key in row.get("client", {}):
                start, end = row["client"][key]
                wait = round((end[2] - start[2]) / 1e6, 4)
            print(i + 1, row.get("phase", row["hold"]), key, total, *times,
                  round((hi-lo) / 1e6, 4), wait, trace["atDispose"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    data = list(map(json.loads, args.archive.read_text().splitlines()))
    show(data, replay(data, args.controls))
