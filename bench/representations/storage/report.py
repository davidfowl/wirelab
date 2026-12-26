"""Validate the paired captures and compare allocation separately from process memory."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

from bench.representations.once.report import ENGINES, report
from .blood.probe import CASES as FIELDS

CASES = ("small", "wide", "absent", "one", "large", "fixed", "many", "echo")


def allocations(root):
    with (root / "alloc.csv").open() as source:
        rows = list(csv.DictReader(source))
    values = {(r["engine"], r["case"], r["build"], int(r["repeat"])): float(r["bytes_per_exchange"])
              for r in rows}
    assert len(values) == len(rows) == 8 * len(CASES)
    for engine in ("csharp", "rust"):
        for case in CASES:
            pair = [median(values[engine, case, build, i] for i in range(2)) for build in ("before", "after")]
            assert min(pair) > 0
            print(engine, case, "B/exchange", *(round(x, 2) for x in pair))
    expected = {"wire.bench_" + name: 1 + count * (1 + size + (120 if size else 0))
                for name, _, count, size in FIELDS}
    for build in ("before", "after"):
        rows = json.loads((root / "blood" / (build + ".json")).read_text())["rows"]
        assert len(rows) == len(expected) and {r["name"]: r["ck"] for r in rows} == expected
        for r in rows:
            print("blood", build, r["name"], r["heap_bytes"], "B", r["allocs"], "allocations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    root = args.root.resolve()
    allocations(root)
    for engine in ENGINES:
        report(root / (engine + ".csv"), [engine], CASES)
        report(root / "repeat" / (engine + ".csv"), [engine], ["one", "large", "wide", "fixed", "echo"], 16384)
    report(root / "mixed.csv", ENGINES, ["mixed"], 8192)
