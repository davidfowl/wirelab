"""Replay short, longer and padded passes. Allocation counters run separately."""
import argparse
import csv
import json
from math import isfinite
from pathlib import Path
from statistics import median

from bench.representations.once.report import ENGINES, report


def timing(path, engine, cases, count, signatures):
    # Match once.run.compare, including rotations and alternating process order.
    with path.open() as source:
        rows = list(csv.DictReader(source))
    expected = [(str(pair), engine, case, build, str(count))
                for pair in range(6)
                for case in cases[pair % len(cases):] + cases[:pair % len(cases)]
                for build in (("after", "before") if pair % 2 else ("before", "after"))]
    keys = ("pair", "engine", "case", "build", "n")
    assert [tuple(row[k] for k in keys) for row in rows] == expected, path
    for row in rows:
        values = [float(row[k]) for k in ("cpu_ns", "warm_kib", "rss_kib", "private_dirty_kib",
                                          "p50_us", "p99_us")]
        assert all(isfinite(v) and v > 0 for v in values) and values[-2] <= values[-1], path
        key = (engine, row["case"])
        signature = row["signature"]
        assert signature and signatures.setdefault(key, signature) == signature, path
    report(path, [engine], cases, count)


def allocations(path):
    with path.open() as source:
        rows = list(csv.DictReader(source))
    samples = {(r["engine"], r["case"], r["build"], int(r["repeat"])): float(r["bytes_per_exchange"])
               for r in rows}
    assert len(samples) == len(rows) == 40
    assert all(isfinite(v) and v > 0 for v in samples.values()), path
    for engine in ["csharp", "rust"]:
        for case in ["small", "many", "wide", "echo", "fixed"]:
            pair = [median(samples[engine, case, build, i] for i in range(2))
                    for build in ["before", "after"]]
            print(engine, case, "B/exchange", *pair)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).parent)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--native", action="store_true")
    mode.add_argument("--native-only", action="store_true", help="replay one native revision pair")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    root = args.root.resolve()
    signatures = {}
    engines = (*ENGINES, "native") if args.native else ENGINES
    if args.native_only:
        engines = ("native",)
    for subdir, count in [("", 4096), ("repeat", 16384), ("padded", 4096)]:
        folder = root / subdir
        if not args.native_only and subdir != "repeat":
            allocations(folder / "alloc.csv")
        for engine in engines:
            cases = ["fixed"] if subdir == "padded" else ["fixed", "small", "echo"]
            timing(folder / (engine + ".csv"), engine, cases, count, signatures)
    if args.native_only:
        raise SystemExit(0)
    for build in ["before", "after"]:
        rows = json.loads((root / (build + ".json")).read_text())["rows"]
        assert len(rows) == 3
        assert {r["name"]: r["ck"] for r in rows} == {
            "wire.bench_short": 3, "wire.bench_padded": 3, "wire.bench_selected": 4}
        for row in rows:
            print(build, row["name"], row["median_ns"], "ns", row["heap_bytes"], "B", row["allocs"], "allocations")
