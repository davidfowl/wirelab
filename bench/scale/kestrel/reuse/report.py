"""Keep the original duplicate gate and compare both input sequences on identical builds."""
import json
from pathlib import Path
from statistics import median
import sys

from ..dated.report import positive, replay, report, require, schedule
from .quiet import COUNT, ORDER
from .run import PATTERNS
from .weak import N

HERE = Path(__file__).parent


def read(folder, name):
    with (folder / (name + ".jsonl")).open() as file:
        return list(map(json.loads, file))


def rotations(rows):
    groups = {key: [] for key in PATTERNS}
    pins = {}
    expected = ((index, pattern) for index, _, _ in schedule()
                for pattern in (("repeat", "change") if index % 2 else ("change", "repeat")))
    for row, (index, pattern) in zip(rows, expected, strict=True):
        require((row["index"], row["pattern"]) == (index, pattern), "pattern order")
        key = row["name"].removesuffix("2")
        require(pins.setdefault(key, row["pins"]) == row["pins"], "pattern build")
        groups[pattern].append(row)
    return {key: replay(group) for key, group in groups.items()}, pins


def quiet(rows, pins):
    changes = {key: [] for key in ("live", "pss", "rss")}
    for i, (row, name) in enumerate(zip(rows, ORDER, strict=True)):
        require((row["index"], row["name"], row["pins"]) == (i, name, pins[name]), "quiet build")
        require(row["resumed"] == COUNT, "incomplete restart")
        require(all(positive(row[k]) for k in ("fill_ns", "wait_ns", "drain_ns"))
                and row["wait_ns"] >= 250_000_000, "interval")
        for stage in ("empty", "quiet"):
            require(all(positive(row[stage][k]) for k in changes)
                    and row[stage]["rss"] >= row[stage]["pss"], "memory")
        for key in changes:
            changes[key].append(row["quiet"][key] - row["empty"][key])
    # Positive = more retained on the candidate. Pair each adjacent launch.
    return {k: [(values[i+1] - values[i]) * (1 if ORDER[i] == "stock" else -1)
                for i in range(0, len(values), 2)] for k, values in changes.items()}


def reachability(rows, pins):
    hosts = set()
    for row, name in zip(rows, ORDER[:4], strict=True):
        require(row["name"] == name and row["library"] == pins[name]["Http11.dll"], "wrong library")
        hosts.add(row["host"])
        for stage in ("held", "changed", "closed"):
            seen, target, host = row[stage]
            require(seen == N and 0 <= target <= N and 0 <= host <= N, "weak samples")
    require(len(hosts) == 1, "changed weak host")


def savings(table, size):
    diffs = []
    for index in range(1, 7):
        for suffix in ("", "2"):
            diffs.append(table[size, index, "stock"+suffix]["allocated"] -
                         table[size, index, "shared"+suffix]["allocated"])
    return [round(float(f(diffs)), 2) for f in (min, median, max)]


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    tables, builds = rotations(read(path, "trials"))
    for pattern, samples in tables.items():
        print(pattern)
        report(samples)
        for size in (3, 65536):
            print(size, "allocated bytes saved, min/median/max", savings(samples, size))
    snapshots = read(path, "quiet")
    for key, deltas in quiet(snapshots, builds).items():
        print(key, deltas, "median bytes/peer", median(deltas) * (1 if key == "live" else 1024) / COUNT)
    live = [row["quiet"]["live"] for row in snapshots]
    print("populated live differences", [(live[i+1] - live[i]) * (1 if ORDER[i] == "stock" else -1)
                                         for i in range(0, len(live), 2)])
    refs = read(path, "weak")
    reachability(refs, builds)
    for r in refs:
        print(r["name"], r["held"], r["changed"], r["closed"])
