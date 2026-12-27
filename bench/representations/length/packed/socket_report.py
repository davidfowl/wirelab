"""Check paired CPU recordings, echo signatures and independent meter readings."""
import csv
from math import isfinite
from pathlib import Path
from statistics import median
import sys

from ...once.report import report

CASES = ("fixed", "medium", "padded", "small", "echo")


def check(root):
    if not __debug__:
        raise RuntimeError("enable assertions")
    serial = root.resolve() / "serial.csv"
    report(serial, ["csharp"], CASES, 4096)
    with serial.open() as source:
        rows = list(csv.DictReader(source))
    assert len({r["signature"] for r in rows if r["case"] in CASES[:3]}) == 1
    for row in rows:
        assert row["signature"]
        for key in ("cpu_ns", "warm_kib", "rss_kib", "private_dirty_kib", "p50_us", "p99_us"):
            assert 0 < float(row[key]) < float("inf")
    with (root / "alloc.csv").open() as source:
        meter = list(csv.DictReader(source))
    readings = {(r["case"], int(r["pair"]), r["build"]): float(r["bytes_per_exchange"]) for r in meter}
    assert len(meter) == len(readings) == 4 * len(CASES)
    assert all(isfinite(b) and b > 0 for b in readings.values())
    for case in CASES:
        before, after = [median(readings[case, p, build] for p in range(2))
                         for build in ("before", "after")]
        print(case, "B/exchange", round(before, 2), "to", round(after, 2))


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent)
