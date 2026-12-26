"""Replay the eight blocks without a .NET SDK or live benchmark."""
from fractions import Fraction
import json
from pathlib import Path
import re
from statistics import median
import sys

CASES = ("links", "absolute", "escaped", "long-target")
ARMS = ("same1", "same2", "stock", "slice")
ORDER = ("0123", "0132", "1023", "1032", "2301", "3201", "2310", "3210")


def validate(rows):
    data = {}
    libraries = {}
    drivers = set()
    expected = ((block, ARMS[int(index)]) for block, order in enumerate(ORDER, 1) for index in order)
    for key, row in zip(expected, rows, strict=True):
        if type(row["block"]) is not int or (row["block"], row["arm"]) != key:
            raise ValueError(f"unexpected block or arm at {key}")
        driver, library = row["driver"], row["library"]
        if not all(re.fullmatch("[0-9a-f]{64}", value) for value in (driver, library)):
            raise ValueError("bad digest")
        drivers.add(driver)
        variant = row["arm"] == "slice"
        if library != libraries.setdefault(variant, library):
            raise ValueError("library changed between launches")
        samples = row["samples"]
        if tuple(s["name"] for s in samples) != CASES:
            raise ValueError("workload order")
        peak = 0
        for s in samples:
            if s["count"] != 16384 or any(type(s[k]) is not int or s[k] <= 0 for k in
                                           ("count", "cpuTicks", "elapsedTicks", "bytes", "peakBytes")):
                raise ValueError("invalid counter")
            if s["peakBytes"] < peak:
                raise ValueError("falling process peak")
            peak = s["peakBytes"]
        data[key] = dict(zip(CASES, samples))
    if len(drivers) != 1 or len(set(libraries.values())) != 2 or drivers.intersection(libraries.values()):
        raise ValueError("expected one driver and two libraries")
    return data


def compare(pairs):
    cpu, wall = (median(Fraction(b[k] - a[k], a[k]) for a, b in pairs)
                 for k in ("cpuTicks", "elapsedTicks"))
    slower = sum(b["cpuTicks"] > a["cpuTicks"] and b["elapsedTicks"] > a["elapsedTicks"]
                 for a, b in pairs)
    return cpu, wall, slower, slower >= 7 and min(cpu, wall) > Fraction(5, 100)


def savings(pairs):
    return [Fraction(a["bytes"] - b["bytes"], a["count"]) for a, b in pairs]


def report(folder):
    with (folder / "runs.jsonl").open() as log:
        data = validate(map(json.loads, log))
    for left, right in (ARMS[:2], ARMS[2:]):
        print(right, "vs", left, "CPU / elapsed / slower both / thread B per request / bytes saved in block order")
        for name in CASES:
            pairs = [(data[i, left][name], data[i, right][name]) for i in range(1, 9)]
            cpu, wall, slower, flag = compare(pairs)
            a, b = [median(s["bytes"] / s["count"] for s in arm) for arm in zip(*pairs)]
            print(name, f"{float(cpu):+.1%} {float(wall):+.1%} {slower}/8 {a:.2f}/{b:.2f}",
                  [str(value) for value in savings(pairs)], "investigate" if flag else "")
    for arm in ARMS:
        peaks = [data[i, arm][CASES[-1]]["peakBytes"] for i in range(1, 9)]
        print(arm, "median process peak MiB", round(median(peaks) / 2**20, 2))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "results")
