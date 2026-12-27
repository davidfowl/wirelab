"""Replay both cold orders, including the original driver and active peak verdicts."""
import argparse
import json
import subprocess
from pathlib import Path

from bench.soak import run
from ..burst.replay import replay as bursts
from ..live_buffer.body_size.workers.maps.observe import KEYS, validate
from ..live_buffer.body_size.workers.maps.replay import GROUPS
from ..parked_collect.check import grants
from ..report import read, require
from ..shared_stage import probe
from .capture import ARMS, PLAN
from . import waits

HERE = Path(__file__).parent
PINS = dict(ordinary="381c55a07616e2c84168de3507d9e534f77a713acfbe5017b228dad88a15baf2",
            shared="ea01b62b7f5081bd4635da33aa1ee057f6e018f5739a0637f51ba6ff638f4563",
            both="1b6e2d6663aab0e045198f75beab062ddfb142c4cb2feabe5118976d65eeac4c")


def records(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def observe(cut, row, old):
    require(all(cut[k] == row[k] for k in ("work", "start", "build", "period", "quiet_kib")),
            "quiet sample identity")
    groups = cut["groups"]
    require({"nh", "stack", "other"} <= groups.keys() <= GROUPS and cut["scan_ns"] > 0, "groups")
    for group in groups.values():
        require(group.keys() == set(KEYS) | {"regions"} and group["regions"] > 0 and
                all(type(v) is int for v in group.values()), "mapping fields")
        validate(group)
    seen = received = 0
    for prev, task in zip(old, cut["tasks"], strict=True):
        require(len(task) == 3 and all(type(x) is int and x >= y for x, y in zip(task, prev, strict=True)),
                "task counter regression")
        seen += task[0] > 0
        received += task[0] - prev[0]
    require(0 < seen <= run.WORKERS and received > row["served"], "no incoming work")
    return seen


def check(row):
    require(row["threads"] == run.WORKERS + 2 and row["sockets"] == 2
            and row["driver_ns"] > 0 and row["queued_ns"] >= 0,
            "threads or scheduler")
    if row["work"] == "partial":
        require(row["prefix_bytes"] == 8 and row["free_during"] == 0, "partial grants")
        peak = row["paused_kib"], row["after_kib"]
        require(min(peak) > 0 and max(peak) == row["wave_peak_kib"], "partial peak")
    else:
        require(all(row[k] == 0 for k in ("prefix_bytes", "free_during", "paused_kib", "after_kib"))
                and row["wave_peak_kib"] == row["rss_kib"], "unexpected partial")


def gaps(scans):
    # Use the same first quiet sample for *every* comparison. A smaller
    # growth can be harder to remove if a different mapping grew.
    huge = [sum(group["AnonHugePages"] for group in cut["groups"].values()) for cut in scans]
    for cut, h in zip(scans[1:], huge[1:], strict=True):
        yield scans[0]["quiet_kib"], cut["quiet_kib"], huge[0], h


def deficit(first, later, old, new):
    needed = max(0, later - 11 * first // 10)
    require((needed > 0) == (later > run.GROWTH * first), "growth arithmetic")
    return needed, max(0, needed - max(0, new - old))


def prove(orders):
    points = []
    for _, _, cuts in orders:
        start = 0
        for i, cut in enumerate(cuts):
            if not cut["period"]:
                start = i
            else:
                points.extend(gaps([cuts[start], cut]))
    output = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Gap.lean",
         *(",".join(map(str, point)) for point in points)], text=True, timeout=90)
    require([tuple(map(int, line.split())) for line in output.splitlines()] ==
            [deficit(*point) for point in points], "Lean growth bounds")


def trials(attempts, samples, cuts, pins, reverse):
    order = ARMS[::-1] if reverse else ARMS
    results = bursts(attempts, samples, order=order, work_plan=PLAN)
    require({row["build"]: row["sha256"] for row in attempts} == pins, "wrong builds")
    require(len(cuts) == len(samples), "missing quiet scans")
    offset = 0
    for result in results:
        n = PLAN[result["work"]][1]
        rows = samples[offset:offset + n]
        scans = cuts[offset:offset + n]
        old = [[0, 0, 0]] * (run.WORKERS + 1)
        readers = []
        for row, cut in zip(rows, scans, strict=True):
            check(row)
            readers.append(observe(cut, row, old))
            old = cut["tasks"]
        later = max(range(1, n), key=lambda i: rows[i]["quiet_kib"])
        nh = [cut["groups"]["nh"]["Rss"] for cut in scans]
        needed, residual = zip(*(deficit(*point) for point in gaps(scans)), strict=True)
        result.update(needed=max(needed), residual=max(residual),
                      first=rows[0]["quiet_kib"], later=rows[later]["quiet_kib"],
                      readers=readers[0], new=readers[later] - readers[0],
                      nh_delta=nh[later] - nh[0], ceiling=rows[0]["ceiling_kib"],
                      steady=min(r["steady_min"] for r in rows), slowest=max(r["slowest_ms"] for r in rows))
        for key in ("errors", "refused", "cut", "reset", "driver_ns", "queued_ns"):
            result[key] = sum(r[key] for r in rows)
        offset += n
    return results


def load(folder):
    work = folder / "work"
    return list(read(work, "attempts.csv")), list(read(work, "samples.csv")), records(folder / "quiet.jsonl")


def verify(folder):
    orders = [load(folder / name) for name in ("first", "review")]
    pins = {row["build"]: row["sha256"] for row in orders[0][0]}
    if folder.resolve() == HERE.resolve():
        require(pins == PINS, "archive digests")
    results = [trials(*order, pins, reverse) for reverse, order in enumerate(orders)]
    prove(orders)
    for (arm, workers), row in zip(waits.CASES, records(folder / "waits.jsonl"), strict=True):
        print(arm, workers, waits.check(row, arm, workers, pins[arm]))
    require(probe.verify(folder / "both.jsonl", "shared") == pins["both"], "mapping digest")
    grants(folder, {"both": pins["both"]})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    for rows in verify(parser.parse_args().folder):
        print(*rows[0])
        for result in rows:
            print(*result.values())
