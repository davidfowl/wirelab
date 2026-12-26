"""Alternate allocation policies under the live-buffer probe schedule."""
import argparse
import json
from contextlib import ExitStack
from pathlib import Path

from bench.soak import run
from ...report import read, require
from ...turnover.measure import payloads
from ..capture import ORDER, SLOTS, series
from ..replay import summarize

POLICIES = ("grow", "reserve")


def order(start):
    return POLICIES[::-1] if start % 2 else POLICIES


def check_builds(hashes, expected):
    require(len(set(hashes.values())) == 2, "same binary")
    require(hashes == expected, "wrong allocation policy")


def capture(folder, binaries, expected):
    payloads()
    folder.mkdir()
    failed = False
    with ExitStack() as files:
        runs = {name: series(binary, folder / name, files)
                for name, binary in zip(POLICIES, binaries, strict=True)}
        check_builds({name: pair[0] for name, pair in runs.items()}, expected)
        for start in range(len(ORDER)):
            for name in order(start):
                failed |= runs[name][1](start)
    return int(failed)


def compare(folder, expected):
    results, intervals, hashes = {}, {}, {}
    for name in POLICIES:
        path = folder / name
        results[name], probes = summarize(path)
        hashes[name] = next(read(path, "attempts.csv"))["sha256"]
        connects = list(read(path, "uploads.csv"))
        waves = list(read(path, "waves.csv"))
        for start in range(len(ORDER)):
            intervals[name, start] = (
                min(u["connect"] for u in connects if u["start"] == start),
                max(w["finish"] for w in waves if w["start"] == start))
        require(all(p["capacity"] == SLOTS * run.LARGEST for p in probes if p["live"]),
                "different live capacity")
    check_builds(hashes, expected)
    check_order(intervals)
    return results


def check_order(intervals):
    previous = 0
    for start in range(len(ORDER)):
        for name in order(start):
            begin, finish = intervals[name, start]
            require(previous < begin < finish, "traffic order")
            previous = finish


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--capture", nargs=2, metavar=("GROW", "RESERVE"), type=Path)
    parser.add_argument("--builds", type=Path, default=Path(__file__).with_name("builds.json"))
    args = parser.parse_args()
    expected = json.loads(args.builds.read_text())
    status = capture(args.folder, args.capture, expected) if args.capture else 0
    results = compare(args.folder, expected)
    for start, release in enumerate(ORDER):
        for name in order(start):
            r = results[name][start]
            print(start, release, name, r["quiet"], r["growth"], r["high"], r["misses"],
                  r["over"], round(r["server_us"], 1), round(r["dispatch_ms"], 2), r["p99_ms"])
    raise SystemExit(status)
