"""Require two copies and five rounds. Test CPU separately from allocation."""
from fractions import Fraction as F
from itertools import product
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from .build import HERE
from .run import MODES, SIZES, schedule, driver
from ...dated.report import gates, positive, require


def controls(lines):
    codes = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE.parent / "Fields.lean"],
        text=True, timeout=90).strip()
    require(len(codes) == 80 and codes.count("4") == 4, "Lean choices")
    cases = product((3, 65536), (*MODES, "alias"))
    for (size, name), line in zip(cases, lines, strict=True):
        expected = codes.replace("4", "3") if name == "alias" else codes
        require(line.split() == [str(size), name, expected], "wrong response choice")


def replay(rows):
    table, pins, seen = {}, None, set()
    n = driver.MEASURE * driver.PER_CONNECTION
    for key, row in zip(schedule(), rows, strict=True):
        require((row["index"], row["kind"], row["name"]) == key, "order")
        require(row["engine"] == "C#" and row["core"] is None, "runtime")
        if pins is None:
            pins = row["pins"]
            require(set(pins) == set(driver.FILES) and
                    all(re.fullmatch("[a-f0-9]{64}", v) for v in pins.values()), "manifest")
        require(row["pins"] == pins, "changed binary")
        require((row["size"], row["warm"], row["connections"]) ==
                (SIZES[key[1]], driver.WARM * driver.PER_CONNECTION, driver.MEASURE), "window")
        wall, clients = row["wall_ns"], row["clients"]
        require(positive(wall) and len(clients) == driver.LANES and
                all(0 <= a < b <= wall and positive(cost) and count == n // driver.LANES
                    for a, b, cost, count in clients), "clients")
        identity = wall, row["cpu_ns"], tuple(map(tuple, clients))
        require(identity not in seen, "duplicate process")
        seen.add(identity)
        for name, length in (("all", n), ("fresh", driver.MEASURE), ("reused", n - driver.MEASURE)):
            count, p50, p99, slow = row[name]
            require(count == length and 0 < p50 <= p99 <= slow <= wall, "ranks")
        for i in (1, 2, 3):
            low, high = sorted([row["fresh"][i], row["reused"][i]])
            require(low <= row["all"][i] <= high and (i < 3 or row["all"][i] == high), "combined")
        before, after = row["pss_kib"]
        require(0 < min(before, after) <= max(before, after) <= row["peak_kib"]
                and positive(row["cpu_ns"]) and positive(row["allocated"]), "process")
        table[key] = dict(cpu=F(row["cpu_ns"], n * 1000), allocated=F(row["allocated"], n),
                          rate=F(n * 10**9, wall), p50=F(row["all"][1], 10**6),
                          p99=F(row["all"][2], 10**6), first=F(row["fresh"][2], 10**6),
                          reused=F(row["reused"][2], 10**6), peak=F(row["peak_kib"], 1024),
                          before=F(before, 1024), after=F(after, 1024),
                          client=F(sum(c[2] for c in clients), n * 1000),
                          start=F(max(c[0] for c in clients), 10**6))
    return table


def outcome(table, kind):
    wins, lower, fewer, savings, ratios = 0, 0, 0, [], []
    for i in range(1, 6):
        def pair(mode, key):
            return [table[i, kind, mode + s][key] for s in ("", "2")]
        cache, base = [pair(name, "cpu") for name in ("cache", "borrow")]
        wins += gates(cache, base)
        lower += max(cache) < min(base)
        ratios.extend(c / b for c, b in zip(cache, base, strict=True))
        cache, base = [pair(name, "allocated") for name in ("cache", "borrow")]
        fewer += max(cache) < min(base)
        savings.extend(b - c for c, b in zip(cache, base, strict=True))
    return wins, lower, fewer, median(ratios), [f(savings) for f in (min, median, max)]


def separation(rows):
    # Equal window sizes make the original rule on CPU per GET equivalent
    # to the Lean rule on raw process CPU nanoseconds.
    cpu = {(r["index"], r["kind"], r["name"]): r["cpu_ns"] for r in rows}
    args, expected = [], []
    for kind in SIZES:
        for i in range(1, 6):
            values = [cpu[i, kind, mode + suffix] for mode in ("cache", "borrow") for suffix in ("", "2")]
            args.append(",".join(map(str, values)))
            expected.append(str(gates(values[:2], values[2:])).lower())
    actual = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Separation.lean", *args],
        text=True, timeout=90)
    require(expected == actual.splitlines(), "CPU separation disagreement")


def report(table):
    for kind in SIZES:
        for mode in MODES:
            rows = [table[i, kind, mode + suffix] for i in range(1, 6) for suffix in ("", "2")]
            print(kind, mode, {k: round(float(median(r[k] for r in rows)), 3) for k in rows[0]})
        wins, lower, fewer, ratio, saved = outcome(table, kind)
        print("CPU gate", wins, "lower", lower, "fewer bytes", fewer,
              "paired CPU %", round(float(100 * (ratio - 1)), 2),
              "B saved", [round(float(v), 2) for v in saved])


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    controls((folder / "controls.txt").read_text().splitlines())
    rows = list(map(json.loads, (folder / "trials.jsonl").read_text().splitlines()))
    table = replay(rows)
    separation(rows)
    report(table)
