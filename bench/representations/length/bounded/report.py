"""Replay complete heads, socket timing rotations and allocation counts."""
from math import isfinite
from pathlib import Path
from statistics import median
import sys

from bench.representations.borrowing.report import read
from bench.representations.borrowing.run import ORDERS
from .alloc import CASES as METER
from .build import BUILDS
from .heads import COUNT
from .run import CASES, ROUNDS


def summarize(mode, case, key, table, scale):
    def series(label):
        xs = [float(table[i, label][key]) / scale for i in range(8)]
        assert all(isfinite(x) and x > 0 for x in xs)
        return xs

    a, decimal, trial, b = map(series, BUILDS)
    center = [(x + y) / 2 for x, y in zip(a, b)]
    gap = median(100 * abs(x - y) / c for x, y, c in zip(a, b, center))

    def comparison(xs):
        delta = median(100 * (x / c - 1) for x, c in zip(xs, center))
        lower = sum(x < min(y, z) for x, y, z in zip(xs, a, b))
        return f"{median(xs):.1f} {delta:+.1f}% {lower}/8"

    incremental = median(100 * (x / y - 1) for x, y in zip(trial, decimal))
    print(mode, case, "ns_per_head" if mode == "heads" else key, f"base {median(center):.1f} gap {gap:.1f}%",
          "decimal", comparison(decimal), "trial", comparison(trial),
          f"trial/decimal {incremental:+.1f}%")


def timing(root, mode, signatures):
    rows = read(root / (mode + ".csv"))
    heads = mode == "heads"
    cases = COUNT if heads else CASES
    assert len(rows) == len(cases) * 32
    for case in cases:
        n = COUNT[case] if heads else ROUNDS[mode] * 64
        group = [r for r in rows if r["case"] == case]
        table = {(int(r["round"]), r["build"]): r for r in group}
        assert len(group) == len(table) == 32
        for i in range(8):
            for j, k in enumerate(ORDERS[i % 4]):
                row = table[i, BUILDS[k]]
                assert int(row["order"]) == j and int(row["n"]) == n
                if not heads:
                    assert int(row["warm_kib"]) > 0 and float(row["p99_us"]) >= float(row["p50_us"]) > 0
                    assert row["signature"] and signatures.setdefault(case, row["signature"]) == row["signature"]
        if heads:
            summarize(mode, case, "total_cpu_ns", table, n)
        else:
            for key in ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"):
                summarize(mode, case, key, table, 1)


def allocations(root):
    rows = read(root / "alloc.csv")
    assert len(rows) == len(METER) * 3
    data = {(r["build"], r["case"]): r for r in rows}
    for case, (_, selected, status) in METER.items():
        levels = []
        for build in BUILDS[:-1]:
            row = data[build, case]
            kept = selected and (not status or build != "trial")
            assert int(row["checksum"]) == (status or 3) + kept
            count, size = float(row["allocations"]), float(row["bytes"])
            assert isfinite(count) and isfinite(size)
            assert (count > 0 and size > 0) if kept else (count == size == 0)
            levels.append((count, size))
        assert levels[0] == levels[1]
        if not status:
            assert levels[0] == levels[2]
        print(case, "allocations and bytes", *levels)


def combined(root):
    for case in CASES:
        changes, gaps = [], []
        wins = 0
        for path in ("serial", "repeat", "recheck/repeat", "quiet/repeat"):
            data = {(int(r["round"]), r["build"]): float(r["cpu_ns"])
                    for r in read(root / (path + ".csv")) if r["case"] == case}
            for i in range(8):
                a, b, trial = (data[i, build] for build in ("before", "copy", "trial"))
                center = (a + b) / 2
                changes.append(100 * (trial / center - 1))
                gaps.append(100 * abs(a - b) / center)
                wins += trial < min(a, b)
        print("combined", case, f"CPU {median(changes):+.1f}% gap {median(gaps):.1f}% {wins}/32")


def report(root):
    signatures = {}
    for mode in ("heads", *ROUNDS):
        timing(root, mode, signatures)
    print("Independent repeat")
    for mode in ("heads", "repeat"):
        timing(root / "recheck", mode, signatures)
    print("Rotated cores after the portable suite")
    timing(root / "quiet", "repeat", signatures)
    combined(root)
    allocations(root)
    sizes = read(root / "codegen.csv")
    assert [r["build"] for r in sizes] == list(BUILDS[:-1])
    for row in sizes:
        assert all(int(v) > 0 for k, v in row.items() if k != "build")
        print(row["build"], "text bytes", row["text"], "read_fields", row["read_fields"],
              "parse_field", row["parse_field"])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
