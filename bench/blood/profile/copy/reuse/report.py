"""Replay complete matched server and driver windows."""
import json
from pathlib import Path
import re
from statistics import median
import sys

from ...check import require, validate_batch, validate_timing
from .run import MODES, WORK, schedule

SAVED = Path(__file__).with_name("trials.jsonl")


def validate(artifacts, rows):
    require(artifacts.keys() == {"server", "load"} and len(set(artifacts.values())) == 2
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in artifacts.values()), "builds")
    for key, row in zip(schedule(), rows, strict=True):
        require((row["trial"], row["case"], row["mode"]) == key, key)
        require(type(row["client_ns"]) is int and row["client_ns"] > 0, key)
        validate_batch(row, key, row["case"])
        validate_timing(row, key, {"trial", "case", "mode", "requests", "dials", "client_ns"}, 1)


def report(path):
    artifacts, *rows = map(json.loads, path.read_text().splitlines())
    validate(artifacts, rows)
    print(artifacts)
    print("case mode server_us/GET client_us/GET runnable_us/GET p50_us p99_us warm_KiB end_KiB")
    for case in WORK:
        group = {mode: [r for r in rows if (r["case"], r["mode"]) == (case, mode)] for mode in MODES}
        for mode, values in group.items():
            costs = [median(r[k] / r["requests"] / 1000 for r in values)
                     for k in ("cpu_ns", "client_ns", "wait_ns")]
            metrics = [median(r[k] for r in values)
                       for k in ("p50_us", "p99_us", "warm_kib", "end_kib")]
            print(case, mode, *(round(v, 3) for v in costs + metrics))
        for mode in MODES[1:]:
            ratios = [r["cpu_ns"] / base["cpu_ns"]
                      for r, base in zip(group[mode], group["fresh"], strict=True)]
            print(case, mode, "vs fresh", *(round(v, 3) for v in ratios),
                  "median", round(median(ratios), 3))
    print("redials", min(r["dials"] for r in rows), max(r["dials"] for r in rows))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else SAVED)
