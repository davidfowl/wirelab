"""Compare four C# builds and a second launch of the original on checked sockets."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from functools import partial
from math import isfinite
from pathlib import Path
import re
import sys

from bench.representations.classification.run import drive_get, fields, pinned, run
from bench.representations.lifetime.report import effect
from bench.representations.storage.mixed import mixed
from .build import BUILDS

PORT = 19742
CASES = ("fixed", "lower", "ignored", "wide", "echo", "mixed")
MIX = ("fixed", "lower", "varied", "echo", "ignored", "wide", "long", "small")
ORDER = (*BUILDS[:2], "copy", *BUILDS[2:])
COLUMNS = ("round", "order", "engine", "case", "build", "n", "cpu_ns", "warm_kib",
           "rss_kib", "private_dirty_kib", "p50_us", "p99_us", "signature")


def schedule():
    # Each build occupies each position once per case. Rotate the first case too.
    for cycle in range(len(ORDER)):
        for case in CASES[cycle:] + CASES[:cycle]:
            start = (cycle + CASES.index(case)) % len(ORDER)
            for position, build in enumerate(ORDER[start:] + ORDER[:start]):
                yield cycle, position, "csharp", case, build


def configure():
    fields()
    run.PORT = PORT
    run.CASES["ignored"] = run.CASES["many"]
    fixed = run.CASES["fixed"]
    assert fixed.count(b"Content-Length") == 1
    for name, spelling in (("lower", b"content-length"), ("varied", b"cOnTeNt-LeNgTh")):
        run.CASES[name] = fixed.replace(b"Content-Length", spelling)
        run.FIXED_PATHS[name] = run.FIXED_PATHS["fixed"]


def compare(root, rounds):
    configure()
    serial = run.drive

    def send(case, rounds):
        # The long-name GET uses two sends split before the first colon.
        # TCP may still deliver them together.
        if case == "long":
            return drive_get(case, rounds, split=True)
        return serial(case, rounds)

    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(COLUMNS)
    signatures = {}
    with ThreadPoolExecutor(max_workers=2) as clients:
        concurrent = partial(mixed, clients=clients, drive=send, names=MIX)
        for cycle, position, engine, case, build in schedule():
            run.drive = concurrent if case == "mixed" else serial
            folder = root / ("before" if build == "copy" else build)
            result = run.measure(folder, engine, case, rounds)
            assert result[0] == rounds * 64
            assert signatures.setdefault(case, result[-1]) == result[-1]
            writer.writerow([cycle, position, engine, case, build, *result])
            sys.stdout.flush()
    run.drive = serial


def report(path, rounds):
    groups = {case: [{} for _ in ORDER] for case in CASES}
    signatures = {}
    with path.open() as source:
        rows = csv.DictReader(source)
        assert rows.fieldnames == list(COLUMNS)
        for row, expected in zip(rows, schedule(), strict=True):
            assert None not in row and tuple(row[k] for k in COLUMNS[:5]) == tuple(map(str, expected))
            cycle, _, _, case, build = expected
            assert int(row["n"]) == rounds * 64
            assert all(isfinite(float(row[k])) and float(row[k]) > 0 for k in COLUMNS[6:-1])
            assert float(row["p50_us"]) <= float(row["p99_us"])
            assert re.fullmatch("[0-9a-f]{16}", row["signature"])
            assert signatures.setdefault(case, row["signature"]) == row["signature"]
            groups[case][cycle][build] = row
    assert signatures["fixed"] == signatures["lower"]
    assert signatures["ignored"] == signatures["wide"]
    for case, samples in groups.items():
        for trial in BUILDS[1:]:
            paired = [dict(sample, after=sample[trial]) for sample in samples]
            for key in ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"):
                base, candidate, change, gap, wins = effect(paired, key)
                print(case, trial, key, f"{base:.1f} {candidate:.1f} {change:+.1f}% "
                      f"gap {gap:.1f}% lower {wins}/{len(ORDER)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="build root or CSV for --report")
    parser.add_argument("--rounds", type=int, default=16, help="connections per sample, 64 exchanges each")
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1 or args.rounds % len(MIX):
        parser.error("enable assertions and use a positive multiple of eight connections")
    if args.report:
        report(args.path, args.rounds)
    else:
        if args.server_cpu is not None:
            run.server = partial(pinned, run.server, args.server_cpu)
        compare(args.path.resolve(), args.rounds)
