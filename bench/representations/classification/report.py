"""Check paired samples, including response equivalence across GET delivery modes."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median

from bench.representations.once.report import ENGINES, report
from .run import SERIAL, BATCH, SPLIT, fields, run


def rows(path):
    with path.open() as source:
        return list(csv.DictReader(source))


def allocations(root):
    samples = rows(root / "alloc.csv")
    values = {(r["engine"], r["case"], r["build"], int(r["repeat"])): float(r["bytes_per_exchange"])
              for r in samples}
    fields()
    assert len(samples) == len(values) == 8 * len(run.CASES)
    for engine in ("csharp", "rust"):
        for case in run.CASES:
            pair = [median(values[engine, case, build, i] for i in range(2)) for build in ("before", "after")]
            assert all(x > 0 and math.isfinite(x) for x in pair)
            print(engine, case, "B/exchange", *(round(x, 2) for x in pair))
    for build in ("before", "after", "compact"):
        data = json.loads((root / "blood" / (build + ".json")).read_text())["rows"]
        assert len(data) == 3 and {r["name"]: r["ck"] for r in data} == {
            "wire.bench_small": 15, "wire.bench_many": 15, "wire.bench_save": 47}
        for r in data:
            print("blood", build, r["name"], round(r["median_ns"], 1), "ns",
                  r["heap_bytes"], "B", r["allocs"], "allocations")


def timings(root, engines):
    for engine in engines:
        signatures = {}
        for directory, cases, n in [("", SERIAL, 4096), ("split", SPLIT, 4096),
                                    ("pipeline", BATCH, 8192), ("repeat", BATCH, 16384)]:
            path = root / directory / (engine + ".csv")
            report(path, [engine], cases, n)
            for sample in rows(path):
                sig = sample["signature"]
                assert sig and signatures.setdefault(sample["case"], sig) == sig
                for key in ["cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"]:
                    assert math.isfinite(float(sample[key])) and float(sample[key]) > 0
    report(root / "mixed.csv", engines, ["mixed"], 8192)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    allocations(args.root.resolve())
    timings(args.root.resolve(), ENGINES)
    timings(args.root.resolve() / "blood" / "compact", ["blood"])
