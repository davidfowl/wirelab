"""Replay matched exchange costs. Smaller is better for every reported metric."""
import argparse
from math import isfinite
from pathlib import Path
from statistics import median

from bench.representations.borrowing.report import read
from .run import CASES, ORDERS


def effect(rows, key):
    baseline, candidate, changes, gaps = [], [], [], []
    wins = 0
    for row in rows:
        a, b, trial = (float(row[name][key]) for name in ("before", "copy", "after"))
        assert all(isfinite(x) and x > 0 for x in (a, b, trial))
        center = (a + b) / 2
        baseline.append(center)
        candidate.append(trial)
        gaps.append(100 * abs(a - b) / center)
        changes.append(100 * (trial / center - 1))
        wins += trial < min(a, b)
    return median(baseline), median(candidate), median(changes), median(gaps), wins


def check(records, engine, rounds):
    assert len(records) == len(ORDERS) * 3 * len(CASES[engine])
    for case in CASES[engine]:
        group = [r for r in records if r["case"] == case]
        assert group and group[0]["signature"] and len({r["signature"] for r in group}) == 1
        assert len(group) == len(ORDERS) * 3
        n = rounds * (16 if case.startswith("fresh_") else 64)
        data = [{} for _ in ORDERS]
        for r in group:
            i, j = int(r["round"]), int(r["order"])
            assert 0 <= i < len(ORDERS) and 0 <= j < 3
            assert r["engine"] == engine and r["build"] == ORDERS[i][j]
            assert r["build"] not in data[i]
            assert int(r["n"]) == n and int(r["warm_kib"]) > 0
            assert float(r["p99_us"]) >= float(r["p50_us"]) > 0
            data[i][r["build"]] = r
        for key in ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"):
            base, trial, change, gap, wins = effect(data, key)
            print(engine, case, key, f"{base:.1f} {trial:.1f} {change:+.1f}% gap {gap:.1f}% lower {wins}/6")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).parent)
    parser.add_argument("--engine", choices=CASES, nargs="+", default=["csharp", "blood", "rattle"])
    parser.add_argument("--rounds", type=int, default=64)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for engine in args.engine:
        check(read(args.root / (engine + ".csv")), engine, args.rounds)
