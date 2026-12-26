"""Validate recorded socket rotations and same-thread allocation costs."""
import argparse
from itertools import permutations
from pathlib import Path
from statistics import median

from bench.representations.lifetime.report import check, read
from .run import CASES, REPEAT, schedule

SHAPES = ("empty", "fixed3", "fixed4096", "split3", "chunked3", "retained3")
BUILDS = ("before", "after", "reuse")
MODES = ("inline", "suspended")


def costs(records):
    expected = {(str(cycle), str(i), name, case, mode)
                for cycle, order in enumerate(permutations(BUILDS)) for i, name in enumerate(order)
                for case in SHAPES for mode in MODES}
    groups = {}
    for row in records:
        key = tuple(row[k] for k in ("round", "order", "build", "case", "mode"))
        if key not in expected or row["n"] != "16384" or int(row["allocated_bytes"]) <= 0:
            raise ValueError(key)
        expected.remove(key)
        groups.setdefault(key[2:], []).append(int(row["allocated_bytes"]) / 16384)
    if expected:
        raise ValueError("missing allocation measurements")
    return {key: median(values) for key, values in groups.items()}


def verify(rows, cases, rounds):
    # Keep the changes to the shared benchmark schedule local to this call.
    previous = schedule.CASES["csharp"]
    try:
        schedule.CASES["csharp"] = cases
        check(rows, "csharp", rounds)
    finally:
        schedule.CASES["csharp"] = previous


def socket_costs(rows, signatures):
    expected = {(str(i), case, build) for i in range(2)
                for case in ("small", "fixed", "large_body", "split_body", "echo", "retained")
                for build in BUILDS}
    groups = {}
    for row in rows:
        key = row["round"], row["case"], row["build"]
        if (key not in expected or row["n"] != "4096" or int(row["allocated_bytes"]) <= 0 or
                row["signature"] != signatures[row["case"]]):
            raise ValueError(key)
        expected.remove(key)
        groups.setdefault(key[1:], []).append(int(row["allocated_bytes"]) / 4096)
    if expected:
        raise ValueError("missing socket measurements")
    return {key: median(values) for key, values in groups.items()}


def report(root):
    results = costs(read(root / "alloc.csv"))
    print("allocated B/request", *BUILDS)
    for case in SHAPES:
        for mode in MODES:
            print(case, mode, *(results[b, case, mode] for b in BUILDS))
    signatures = {}
    for name, cases, rounds in (("socket", CASES, 32), ("repeat", REPEAT, 96),
                                ("reuse", CASES, 32), ("reuse-repeat", REPEAT, 96),
                                ("retained", ("retained",), 96)):
        print(name)
        rows = read(root / (name + ".csv"))
        verify(rows, cases, rounds)
        for row in rows:
            if signatures.setdefault(row["case"], row["signature"]) != row["signature"]:
                raise ValueError("response changed between measurements")
    meter = socket_costs(read(root / "meter.csv"), signatures)
    print("socket allocated B/request", *BUILDS)
    for case in dict.fromkeys(shape for shape, _ in meter):
        print(case, *(round(meter[case, b], 2) for b in BUILDS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    report(args.root)
