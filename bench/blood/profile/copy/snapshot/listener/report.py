"""Replay the paired listener capture. No network, compiler or server needed."""
import json
from pathlib import Path
import re
from statistics import median
import sys

from ....check import require
from ..pressure import incomplete
from .run import CASES, SIZE, WINDOW, schedule

SAVED = Path(__file__).with_name("trials.jsonl")


def validate(manifest, rows):
    require(manifest.keys() == {"binary", "cpu", "kernel"}
            and re.fullmatch("[0-9a-f]{64}", manifest["binary"])
            and isinstance(manifest["kernel"], str) and manifest["kernel"]
            and len(manifest["cpu"]) == 1 and type(manifest["cpu"][0]) is int
            and manifest["cpu"][0] >= 0, "artifact and single CPU")
    order = ("trial", "count", "size", "requested")
    numbers = ("effective", "warm_kib", "held_kib", "server_ns", "client_ns",
               "sent_ns", "wake_ns", "drain_ns")
    for row, key in zip(rows, schedule(), strict=True):
        require(row.keys() == {*order, *numbers, "complete_ns", "settings", "queues"}, key)
        require(tuple(row[k] for k in order) == key and
                all(type(row[k]) is int for k in order), key)
        require(all(type(row[k]) is int and row[k] > 0 for k in numbers), key)
        require(row["sent_ns"] <= row["wake_ns"] <= row["drain_ns"]
                and WINDOW <= row["wake_ns"], key)
        done = row["complete_ns"]
        require(done is None or type(done) is int and row["sent_ns"] <= done <= row["wake_ns"], key)
        for name, minimum in (("queues", 0), ("settings", 1)):
            require(len(row[name]) == row["count"] and
                    all(len(pair) == 2 and all(type(v) is int and v >= minimum for v in pair)
                        for pair in row[name]), key)
    for arm in (0, 2 * SIZE):
        require(len({r["effective"] for r in rows if r["requested"] == arm}) == 1,
                "listener setting changed")
    require(len({tuple(pair) for row in rows for pair in row["settings"]}) == 1,
            "unmatched clients")


def on_time(row):
    return row["complete_ns"] is not None and row["complete_ns"] <= WINDOW


def report(path):
    manifest, *rows = map(json.loads, path.read_text().splitlines())
    validate(manifest, rows)
    print(manifest, "rcvbuf,mss", rows[0]["settings"][0])
    if len({r["effective"] for r in rows}) == 1:
        print("Warning: no listener setting difference. Do not infer queue relief.")
    print("readers bytes requested effective on_time incomplete TX_KiB PSS_delta_KiB "
          "server_us/GET driver_us/GET max_on_time_ms")
    for count, size in CASES:
        for requested in (0, 2 * SIZE):
            group = [r for r in rows if (r["count"], r["size"], r["requested"]) ==
                     (count, size, requested)]
            done = [r["complete_ns"] / 1e6 for r in group if on_time(r)]
            pending = sum(incomplete(q, size) for r in group for q in r["queues"])
            queued = median(sum(tx for tx, _ in r["queues"]) for r in group) / 1024
            held = median(r["held_kib"] - r["warm_kib"] for r in group)
            per_get = [median(r[k] for r in group) / (2 * count + 1) / 1000
                       for k in ("server_ns", "client_ns")]
            print(count, size, requested, group[0]["effective"], f"{len(done)}/{len(group)}",
                  f"{pending}/{len(group) * count}", f"{queued:.1f}", held,
                  *(f"{v:.1f}" for v in per_get), f"{max(done):.3f}" if done else "-")
    for name in ("sent_ns", "wake_ns", "drain_ns"):
        print("max", name, max(r[name] for r in rows))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else SAVED)
