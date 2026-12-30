"""Replay every arm, including failed service. A delivered 503 earns no credit."""
from argparse import ArgumentParser
from itertools import groupby
import json
from pathlib import Path

from .. import report, load
from .run import COSTS, MODES


def check_waiter(mode, queue):
    expected = 503 if mode == "adaptive" else 200
    if queue["owners"] != 8 or queue["status"] != expected or queue["age_upper_us"] >= 600_000:
        raise ValueError("unconfirmed waiter under high CPU")
    if mode == "paced" and queue["service_upper_us"] < 8_000:
        raise ValueError("GET verified too soon for an eight millisecond wait")
    total = queue["connect_send_us"] + queue["queue_wait_us"] + queue["service_upper_us"]
    if abs(total - queue["total_us"]) > 2:
        raise ValueError("queue clocks do not add up")


def progress(rows):
    # A window gets credit only for scheduled GETs with a verified 200.
    # Skipped offers still cost the lane a turn. This is not a bound on
    # time between individual response bytes.
    totals = [0] * load.LANES
    empty = [0] * load.LANES
    worst = 0
    for w in rows:
        counts = w["served"]
        if (len(counts) != load.LANES or sum(counts) != w["successful"] or min(counts) != w["min_lane"]
                or any(type(n) is not int or not 0 <= n <= w["offered"] // load.LANES for n in counts)):
            raise ValueError("incorrect lane counts")
        for i, n in enumerate(counts):
            totals[i] += n
            empty[i] = 0 if n else empty[i] + 1
        worst = max(worst, *empty)
    return totals, worst


def validate(trials):
    if not trials:
        raise ValueError("missing trials")
    expected = [(c, m) for c in COSTS for m in MODES]
    visits = []
    schedule = None
    results = []
    for t in trials:
        visits.append((t["round"], t["cost"], t["mode"]))
        if t["artifacts"] != trials[0]["artifacts"]:
            raise ValueError("different server binaries")
        check_waiter(t["mode"], t["queue"])
        signature = [t[k] for k in ("millicores", "mib", "interval_ns")]
        signature.extend((w["phase"], w["offered"]) for w in t["windows"])
        if schedule is not None and schedule != signature:
            raise ValueError("different traffic or triggers")
        schedule = signature
        stats = t["callbacks"]
        if stats["started"] < stats["completed"] or stats["short"] + stats["long"] > stats["started"]:
            raise ValueError("invalid work counts")
        if t["mode"] != "paced" and (stats["short"] or stats["long"]):
            raise ValueError("baseline paced a GET")
        if not any(w["errors"] for w in t["windows"]):
            delivered = sum(w["successful"] for w in t["windows"])
            if delivered != stats["completed"] or delivered != stats["started"]:
                raise ValueError("completed work disagrees with clients")
        windows = groupby(t["windows"], key=lambda w: w["phase"])
        for row, (phase, block) in zip(report.phases(t), windows, strict=True):
            totals, worst = progress(block)
            if row["phase"] != phase or row["min_lane"] != min(totals):
                raise ValueError("phase does not match observed service")
            results.append(dict(cost=t["cost"], **row, empty_windows=worst,
                                recovery_ms=t["recovery_ms"] if phase == "recovery" else None))
    rounds = max(t["round"] for t in trials)
    if visits != [(n, c, m) for n in range(1, rounds + 1)
                  for c, m in (expected if n % 2 else reversed(expected))]:
        raise ValueError("expected a full comparison in alternating order")
    return results


def replay(path):
    return report.replay(path, check=validate, keys=("server", "cost", "mode", "round"))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--save", type=Path, metavar="RAW_JSONL")
    args = parser.parse_args()
    if args.save:
        trials = [json.loads(line) for line in args.save.read_text().splitlines()]
        report.save(args.directory, trials, validate(trials))
    for row in replay(args.directory):
        if row["phase"] == "sustained":
            print(row["round"], row["cost"], row["mode"], row["successful_per_s"],
                  row["min_lane"], row["empty_windows"], row["cpu_cores"], row["success_p99_us"])
