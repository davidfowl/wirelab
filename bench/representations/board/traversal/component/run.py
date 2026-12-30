"""Checked Native AOT field scans with a separate current-thread allocation pass."""
import argparse
import csv
from pathlib import Path
from statistics import median
import sys

from bench.deployment.footprint.run import child, line
from bench.library import process_clock

CASES = [(size, pos, "array") for size in (2, 14, 62) for pos in ("missing", "first", "last")]
CASES += [(size, "last", "wrapper") for size in (2, 14, 62)]
SCANS = 100_000
ARMS = ("stock", "indexed", "guarded", "repeat")
HEADER = ["batch", "size", "position", "input", "order", "scans"] + [
    arm + unit for unit in ("_cpu_ns", "_bytes_4096") for arm in ARMS]


def schedule():
    first = [(i, case, tuple((i + j) % 4 for j in (0, 1, 3, 2)))
             for i in range(4) for case in (CASES if i % 2 == 0 else reversed(CASES))]
    yield from first
    for i, case, order in reversed(first):
        yield 7 - i, case, order[::-1]


def prefix(i, case, order):
    return [str(i + 1), *map(str, case), "".join(map(str, order)), str(SCANS)]


def expect(proc, value):
    if line(proc) != value:
        raise ValueError("missing " + value)


def run(binary):
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(HEADER)
    with child([binary]) as proc:
        expect(proc, "ready")
        clock = process_clock(proc.pid)
        for i, case, order in schedule():
            cpu, allocated = [0] * 4, [0] * 4
            for arm in order:
                print(arm, *case, SCANS, file=proc.stdin, flush=True)
                expect(proc, "warm")
                start = clock()
                print("go", file=proc.stdin, flush=True)
                expect(proc, "done")
                cpu[arm] = clock() - start
                print("probe", file=proc.stdin, flush=True)
                allocated[arm] = int(line(proc))
            output.writerow(prefix(i, case, order) + cpu + allocated)
        proc.stdin.close()
        if proc.wait(timeout=10):
            raise RuntimeError("scan failed")


def report(path):
    results = {case: [] for case in CASES}
    with path.open() as stream:
        rows = csv.reader(stream)
        if next(rows) != HEADER:
            raise ValueError("header")
        for row, (i, case, order) in zip(rows, schedule(), strict=True):
            if row[:6] != prefix(i, case, order) or len(row) != 14:
                raise ValueError("schedule")
            cpu = [int(n) / SCANS for n in row[6:10]]
            allocated = [int(n) / 4096 for n in row[10:]]
            if min(cpu) <= 0 or min(allocated) < 0:
                raise ValueError("sample")
            results[case].append((cpu, allocated))
    print("size position input | stock indexed guarded repeat ns | B/scan | guarded% vs indexed | gap%")
    for case, samples in results.items():
        effects, gaps = [], []
        for (_, indexed, guarded, repeat), _ in samples:
            center = (indexed + repeat) / 2
            effects.append(100 * (guarded - center) / center)
            gaps.append(100 * abs(indexed - repeat) / center)
        print(*case, *(" ".join(f"{median(x):.2f}" for x in zip(*group)) for group in zip(*samples)),
              f"{median(effects):+.2f} {median(gaps):.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--binary", type=Path)
    options.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.binary:
        run(args.binary)
    else:
        report(args.report)
