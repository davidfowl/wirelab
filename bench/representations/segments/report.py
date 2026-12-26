"""Check complete sample sets and report CPU, memory and tail latency by workload."""
import argparse
import csv
from pathlib import Path
from statistics import median

from bench.representations.once.report import report
from .run import CASES
from .exchanges import summary
from .reader.run import report as reader_report
from .method.report import report as method_report
from bench.csharp.scans.repeat import main as scan_report


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def state(root, reader):
    rows = read(root / "state.csv")
    expected = [(build, method) for build in ("before", "after")
                for method in ("Session", "ReadLineBytes" if build == "before" else reader,
                               "RequestLine", "Fill")]
    assert [(r["build"], r["method"]) for r in rows] == expected
    assert all(int(r["bytes"]) > 0 for r in rows)
    print(root.name, "state machine bytes", [int(r["bytes"]) for r in rows])


def confirmation(path):
    rows = read(path)
    assert len(rows) == 32 and len({r["signature"] for r in rows}) == 1
    for i, row in enumerate(rows):
        assert (row["engine"], row["case"], row["n"]) == ("csharp", "mixed", "8192")
        assert int(row["pair"]) == i // 2
        assert row["build"] == ("before" if i % 4 in (0, 3) else "after")
    for metric in ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"):
        before, after = [[float(r[metric]) for r in rows if r["build"] == label]
                         for label in ("before", "after")]
        changes = [100 * (b / a - 1) for a, b in zip(before, after, strict=True)]
        print("mixed repeat", metric, median(before), median(after),
              round(median(changes), 1), "%", sum(c < 0 for c in changes), "lower pairs")


def replay(root):
    for mode, cases, size in [("serial", CASES["serial"], 4096),
                              ("split", CASES["split"], 4096),
                              ("pipeline", CASES["pipeline"], 8192),
                              ("repeat", CASES["pipeline"], 16384),
                              ("mixed", ["mixed"], 8192)]:
        path = root / (mode + ".csv")
        report(path, ["csharp"], cases, size)
        for row in read(path):
            assert all(float(row[x]) > 0 for x in ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"))
            assert len(row["signature"]) == 16
    counts = read(root / "alloc.csv")
    sizes = {(r["case"], int(r["pair"]), r["build"]): float(r["bytes_per_exchange"]) for r in counts}
    assert len(sizes) == len(counts) == len(CASES["serial"]) * 4
    for case in CASES["serial"]:
        pair = [median(sizes[case, i, label] for i in range(2)) for label in ("before", "after")]
        assert min(pair) > 0
        print(case, "allocated B/exchange", *(round(x, 2) for x in pair))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path(__file__).parent)
    args = parser.parse_args()
    if not __debug__:
        parser.error("use assertions")
    root = args.root.resolve()
    replay(root)
    if root == Path(__file__).resolve().parent:
        replay(root / "inline")
        report(root / "concurrent.csv", ["csharp"], ["mixed"], 16384)
        confirmation(root / "confirm.csv")
        report(root / "controls.csv", ["csharp"], CASES["controls"], 8192)
        state(root, "ReadMore")
        state(root / "inline", "ReadLineBytes")
        for name in ("inline", "results", "repeat"):
            reader_report(root / "reader" / (name + ".csv"))
        for name in ("results", "repeat"):
            method_report(root / "method" / (name + ".csv"))
        summary(root / "exchanges.csv")
        scan_report(root / "scans.csv")
