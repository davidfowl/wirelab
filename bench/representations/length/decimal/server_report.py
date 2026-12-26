"""Replay response signatures, sample counts and the separate allocation meter."""
import csv
from pathlib import Path
from statistics import median
import sys

from bench.representations.once.report import report
from .server import CASES, configure


def endpoints(path):
    with path.open() as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 12 * 2 * 3 * 2
    for r in rows:
        assert int(r["requests"]) == 32768 and min(int(r["cpu_ticks"]), int(r["bytes"])) > 0
    lookup = {(r["zeros"], r["selected"], int(r["pair"]), r["build"]): r for r in rows}
    for zeros in ("0", "7", "1024"):
        for selected in ("False", "True"):
            print("zeros", zeros, "selected", selected, end=" ")
            for key, scale in (("cpu_ticks", 100), ("bytes", 1)):
                before, after = [[int(lookup[zeros, selected, pair, build][key]) * scale / 32768
                                  for pair in range(12)] for build in ("before", "after")]
                deltas = [100 * (b/a - 1) for a, b in zip(before, after)]
                print("ns" if key == "cpu_ticks" else "B", round(median(before), 2),
                      "to", round(median(after), 2), f"{median(deltas):+.1f}%",
                      f"{sum(x < 0 for x in deltas)}/12 lower", end=" ")
            print()


def controls(path):
    with path.open() as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 24 * 3 * 6
    assert all(int(r["thread_ns"]) > 0 and int(r["requests"]) == 8192 for r in rows)
    lookup = {(r["zeros"], r["selected"], int(r["round"]), r["build"]): r for r in rows}
    for zeros in ("0", "7", "1024"):
        for selected in ("False", "True"):
            def samples(build):
                rows = [lookup[zeros, selected, i, build] for i in range(24)]
                assert sorted(int(r["order"]) for r in rows) == sorted(list(range(3)) * 8)
                return [int(r["thread_ns"]) / 8192 for r in rows]
            first, copy, after = map(samples, ("before", "copy", "after"))
            delta = [100 * (2 * c / (a + b) - 1) for a, b, c in zip(first, copy, after)]
            gap = [200 * abs(a - b) / (a + b) for a, b in zip(first, copy)]
            print("zeros", zeros, "selected", selected, "thread ns", *[round(median(v)) for v in (first, copy, after)],
                  f"change {median(delta):+.1f}%, lower {sum(d < 0 for d in delta)}/24, A/A gap {median(gap):.1f}%")


def check(root):
    controls(root / "control.csv")
    endpoints(root / "endpoint-repeat.csv")
    endpoints(root / "endpoint.csv")
    configure()
    cases = CASES["serial"]
    for rounds in (64, 128):
        path = root / f"serial-{rounds}.csv"
        report(path, ["csharp"], cases, rounds * 64)
        with path.open() as source:
            fixed = [r for r in csv.DictReader(source) if r["case"] in ("fixed", "medium", "padded")]
        assert len({row["signature"] for row in fixed}) == 1
    report(root / "tiered.csv", ["csharp"], ["fixed", "padded", "small"], 16384)
    report(root / "mixed.csv", ["csharp"], ["mixed"], 8192)
    with (root / "alloc.csv").open() as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 4 * len(cases)
    values = {(r["case"], int(r["pair"]), r["build"]): float(r["bytes_per_exchange"]) for r in rows}
    for case in cases:
        before, after = [[values[case, pair, build] for pair in range(2)] for build in ("before", "after")]
        assert min(before + after) > 0
        print(case, "B/exchange", round(median(before), 2), "to", round(median(after), 2),
              "change", round(median(after) - median(before), 2))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    check(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent)
