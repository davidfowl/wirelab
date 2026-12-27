"""Report each launch separately. Windows on a process are correlated."""
import json
from pathlib import Path
import re
from statistics import mean
import sys

from ...check import require, validate_timing
from .run import COUNT, WARMUP, schedule

HERE = Path(__file__).parent
INTERVALS = ("enter_ns", "inner_ns", "finish_ns")


def validate(rows, observed):
    common = {"order", "senders", "label"}
    plan = ((order, n, label) for order, n in schedule() for label in order)
    for row, key in zip(rows, plan, strict=True):
        require((row["order"], row["senders"], row["label"]) == key and type(row["senders"]) is int, key)
        if observed:
            require(row.keys() == common | {"calls", "outside", *INTERVALS}
                    and all(type(row[k]) is int and row[k] >= 0 for k in ("calls", "outside", *INTERVALS))
                    and row["calls"] == WARMUP + COUNT
                    and row["outside"] == (row["calls"] if key[2] == "B" else 0)
                    and sum(row[k] for k in INTERVALS) > 0, key)
        else:
            require(type(row.get("requests")) is int and row["requests"] == COUNT
                    and type(row["dials"]) is int and 0 <= row["dials"] <= COUNT, key)
            validate_timing(row, key, common | {"requests", "dials"}, 1)


def read(folder, observed):
    path = folder / ("observed.jsonl" if observed else "alternate.jsonl")
    manifest, *rows = map(json.loads, path.read_text().splitlines())
    require(manifest.keys() == {"load", "reply", "observed"} and manifest["observed"] is observed
            and all(re.fullmatch("[0-9a-f]{64}", manifest[k]) for k in ("load", "reply")), "manifest")
    validate(rows, observed)
    return manifest, rows


def check(folder):
    first, timed = read(folder, False)
    second, probes = read(folder, True)
    require(first["load"] == second["load"] and first["reply"] != second["reply"], "mixed binaries")
    return timed, probes


def difference(group, metric):
    # C and D have the same code. Their contrast can still change with load.
    a, b, c, d = (mean(metric(r) for r in group if r["label"] == k) for k in "ABCD")
    return b - a, d - c


def report(timed, probes):
    print("Differences B-A, D-C | CPU us/GET | p99 us | PSS KiB | entry, callback, finish ns/call")
    for order, n in schedule():
        def group(rows):
            return [r for r in rows if r["order"] == order and r["senders"] == n]
        values = [
            difference(group(timed), lambda r: r["cpu_ns"] / COUNT / 1000),
            difference(group(timed), lambda r: r["p99_us"]),
            difference(group(timed), lambda r: r["end_kib"]),
            *(difference(group(probes), lambda r: r[k] / r["calls"]) for k in INTERVALS),
        ]
        print(order, n, *[tuple(round(x, 2) for x in pair) for pair in values])
    for n in (1, 4):
        for labels in ("ACD", "B"):
            # Equal weight per launch and per label. Two windows each.
            entries = [mean(r["enter_ns"] / r["calls"] for r in probes
                            if (r["order"], r["senders"], r["label"]) == (order, n, label))
                       for order, count in schedule() if count == n for label in labels]
            print(n, labels, "entry ns, min/mean/max", *map(round, (min(entries), mean(entries), max(entries))))
        for label in "ABCD":
            times = [r for r in timed if (r["senders"], r["label"]) == (n, label)]
            calls = [r for r in probes if (r["senders"], r["label"]) == (n, label)]
            print(n, label, "mean CPU us, p99 us, GET/s and interval ns",
                  round(mean(r["cpu_ns"] / COUNT / 1000 for r in times), 2),
                  round(mean(r["p99_us"] for r in times), 2),
                  round(mean(COUNT * 1e9 / r["wall_ns"] for r in times)),
                  *(round(mean(r[k] / r["calls"] for r in calls)) for k in INTERVALS))


if __name__ == "__main__":
    report(*check(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
