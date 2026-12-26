"""Replay checked response samples, assembly size and allocation probes."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

from bench.representations.once.report import ENGINES, report
from .blood.probe import source
from .run import BATCH, SERIAL


def read(path):
    with path.open() as file:
        return list(csv.DictReader(file))


def sizes(root):
    sizes = read(root / "csharp/size.csv")
    assert [r["build"] for r in sizes] == ["before", "after"]
    assert [int(r["literal_bytes"]) for r in sizes] == [0, 42]
    print("C# DLL, text, IL and literal sizes", sizes)
    capacity = read(root / "rattle/capacity.csv")
    assert len(capacity) == 4
    for row in capacity:
        assert row["build"] in ("base", "trial")
        assert int(row["slots"]) >= int(row["routes"])
        total = int(row["slots"]) * int(row["entry_bytes"]) + int(row["string_capacity"]) + int(row["box_bytes"])
        assert total == int(row["retained_heap_bytes"])
        print("rustc", row["build"], row["routes"], "routes", total, "B retained")
    for build in ("before", "after"):
        data = json.loads((root / "blood" / (build + ".json")).read_text())["rows"]
        _, checks = source(build == "after")
        assert len(data) == len(checks)
        assert {r["name"]: r["ck"] for r in data} == {"wire." + k: v for k, v in checks.items()}
        for r in data:
            print("blood", build, r["name"], r["heap_bytes"], "B", r["allocs"], "allocations")


def compare(root):
    counts = read(root / "alloc.csv")
    samples = {(r["engine"], r["case"], r["build"], int(r["repeat"])): float(r["bytes_per_exchange"])
               for r in counts}
    cases = [*SERIAL, "empty", "unicode", "many", "wide"]
    assert len(samples) == len(counts) == 8 * len(cases)
    for engine in ("csharp", "rust"):
        for case in cases:
            pair = [median(samples[engine, case, build, i] for i in range(2)) for build in ("before", "after")]
            assert min(pair) > 0
            print(engine, case, "B/exchange", *(round(x, 2) for x in pair))
    for engine in ENGINES:
        signatures = {}
        for folder, cases, count in [("", SERIAL, 4096), ("pipeline", BATCH, 8192), ("repeat", BATCH, 16384)]:
            path = root / folder / (engine + ".csv")
            report(path, [engine], cases, count)
            for row in read(path):
                signature = row["signature"]
                assert signature and signatures.setdefault(row["case"], signature) == signature
    report(root / "mixed.csv", ENGINES, ["mixed"], 8192)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path(__file__).parent)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    sizes(args.root)
    compare(args.root.resolve())
