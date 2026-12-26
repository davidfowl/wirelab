"""Replay short, longer and padded passes. Allocation counters run separately."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

from bench.representations.once.report import ENGINES, report


def allocations(path):
    with path.open() as source:
        rows = list(csv.DictReader(source))
    samples = {(r["engine"], r["case"], r["build"], int(r["repeat"])): float(r["bytes_per_exchange"])
               for r in rows}
    assert len(samples) == len(rows) == 40
    for engine in ["csharp", "rust"]:
        for case in ["small", "many", "wide", "echo", "fixed"]:
            pair = [median(samples[engine, case, build, i] for i in range(2))
                    for build in ["before", "after"]]
            assert min(pair) > 0
            print(engine, case, "B/exchange", *pair)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).parent)
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    root = args.root.resolve()
    for subdir, count in [("", 4096), ("repeat", 16384), ("padded", 4096)]:
        folder = root / subdir
        if subdir != "repeat":
            allocations(folder / "alloc.csv")
        for engine in (*ENGINES, "native") if args.native else ENGINES:
            cases = ["fixed"] if subdir == "padded" else ["fixed", "small", "echo"]
            report(folder / (engine + ".csv"), [engine], cases, count)
    for build in ["before", "after"]:
        rows = json.loads((root / (build + ".json")).read_text())["rows"]
        assert len(rows) == 3
        assert {r["name"]: r["ck"] for r in rows} == {
            "wire.bench_short": 3, "wire.bench_padded": 3, "wire.bench_selected": 4}
        for row in rows:
            print(build, row["name"], row["median_ns"], "ns", row["heap_bytes"], "B", row["allocs"], "allocations")
