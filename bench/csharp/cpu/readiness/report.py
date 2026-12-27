"""Replay one complete capture. Never move a deadline to a late release."""
import csv
from itertools import product
from pathlib import Path
import sys

from .run import FIELDS, MODES, OBSERVERS, POOLS, order


def read(stream):
    rows = csv.reader(stream, strict=True)
    if next(rows, None) != FIELDS:
        raise ValueError("wrong schema")
    result = []
    for row, key in zip(rows, order(), strict=True):
        if row[:5] != list(map(str, key)):
            raise ValueError(f"expected trial {key}")
        data = dict(zip(FIELDS, row, strict=True))
        for name in FIELDS[5:]:
            value = int(data[name])
            if str(value) != data[name]:
                raise ValueError(name)
            data[name] = value
        _, pool, _, observer, window = key
        workers = data["max_workers"]
        if (workers != 2 if pool == "limited" else workers <= 2):
            raise ValueError("worker limit")
        ready, resume = data["ready_ns"], data["resume_ns"]
        if ready != -1 and (observer == "blind" or not 0 < ready < resume):
            raise ValueError("invalid observation")
        if not 0 < resume <= data["handler_ns"] <= data["verified_ns"]:
            raise ValueError("out of order")
        deadline = window * 1_000_000
        if data["release_ns"] < deadline or data["completed"] != 6:
            raise ValueError("early release or missing exchanges")
        result.append(dict(data, deadline=deadline))
    return result


def summarize(rows):
    for window, pool, mode, observer in product(("500", "2000"), POOLS, MODES, OBSERVERS):
        key = window, pool, mode, observer
        group = [r for r in rows if (r["window_ms"], r["pool"], r["mode"], r["observer"]) == key]
        gaps = [r["resume_ns"] - r["ready_ns"] for r in group if r["ready_ns"] > 0]
        yield (*key, len(group), sum(r["verified_ns"] <= r["deadline"] for r in group),
               sum(r["resume_ns"] < r["release_ns"] for r in group),
               sum(r["verified_ns"] < r["release_ns"] for r in group),
               len(gaps), max(gaps, default=-1), max(r["verified_ns"] for r in group))


def check(stats):
    for window, pool, mode, observer, count, timely, early, _, seen, *_ in stats:
        if pool == "limited" and mode == "sync":
            if early or (observer == "observe" and not seen):
                raise ValueError(f"{window} ms starvation control inconclusive")
        if mode != "sync" and timely != count:
            raise ValueError(f"{window} ms missed by {pool} {mode} {observer}")


if __name__ == "__main__":
    with Path(sys.argv[1]).open(newline="") as stream:
        stats = list(summarize(read(stream)))
    print("ms pool mode observer trials timely read_before_release verified_before_release "
          "seen max_gap_ns max_verified_ns")
    for row in stats:
        print(*row)
    check(stats)
