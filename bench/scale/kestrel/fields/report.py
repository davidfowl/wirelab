"""Recheck the archive and retain CPU, allocation and timing as distinct outcomes."""
from fractions import Fraction as F
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from ..dated.report import gates, positive, require
from ..dated.run import CORE_HASH, FILES, LANES, MEASURE, PER_CONNECTION, WARM
from .build import HERE
from .run import MODES, SHORT, WIDE, schedule

PAIRS = (("project", "full"), ("route", "project"), ("borrow", "route"),
         ("borrow", "full"), ("full", "kestrel"), ("borrow", "kestrel"))


def controls(lines):
    expected = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Fields.lean"],
                                       text=True, timeout=60).strip()
    require(len(expected) == 80, "Lean count")
    for name, line in zip((*MODES, "first", "neighbor"), lines, strict=True):
        mode, codes = line.split()
        require(name == mode and re.fullmatch("[1-5]{80}", codes), "control shape")
        mismatches = [a != b for a, b in zip(expected, codes, strict=True)]
        counts = sum(mismatches[:64]), sum(mismatches[64:])
        wanted = {"first": (32, 0), "neighbor": (36, 10)}.get(name, (0, 0))
        require(counts == wanted, "wire disagreement")
        print(mode, "differences for repeated and single lines", counts)


def replay(rows):
    table, pins = {}, None
    n = MEASURE * PER_CONNECTION
    for key, row in zip(schedule(), rows, strict=True):
        require(key == (row["index"], row["kind"], row["name"]), "order")
        reference = row["name"].startswith("kestrel")
        require(row["engine"] == ("Kestrel" if reference else "C#")
                and row["core"] == (CORE_HASH if reference else None), "engine")
        if pins is None:
            pins = row["pins"]
            require(pins.keys() == set(FILES) and
                    all(re.fullmatch("[a-f0-9]{64}", p) for p in pins.values()), "manifest")
        require(row["pins"] == pins, "build")
        require((row["size"], row["warm"], row["connections"]) ==
                (3, WARM * PER_CONNECTION, MEASURE), "window")
        wall = row["wall_ns"]
        clients = row["clients"]
        require(positive(wall) and len(clients) == LANES and
                all(0 <= a < b <= wall and positive(cost) and count == n // LANES
                    for a, b, cost, count in clients), "clients")
        for group, length in (("all", n), ("fresh", MEASURE), ("reused", n - MEASURE)):
            count, p50, p99, slow = row[group]
            require(count == length and 0 < p50 <= p99 <= slow <= wall, "ranks")
        for i in (1, 2, 3):
            low, high = sorted([row["fresh"][i], row["reused"][i]])
            require(low <= row["all"][i] <= high and (i < 3 or row["all"][i] == high), "combined")
        before, after = row["pss_kib"]
        require(0 < min(before, after) <= max(before, after) <= row["peak_kib"]
                and positive(row["cpu_ns"]) and positive(row["allocated"]), "process")
        table[key] = dict(cpu=F(row["cpu_ns"], 1000*n), allocated=F(row["allocated"], n),
                          rate=F(n*10**9, wall), tail=F(row["all"][2], 10**6),
                          peak=F(row["peak_kib"], 1024), final=F(after, 1024),
                          client=F(sum(c[2] for c in clients), 1000*n),
                          start=F(max(c[0] for c in clients), 10**6))
    return table


def report(table):
    for kind in (SHORT, WIDE):
        print(kind)
        for name in MODES:
            group = [table[i, kind, name + suffix] for i in range(1, 6) for suffix in ("", "2")]
            print(name, {k: round(float(median(row[k] for row in group)), 2) for k in group[0]})
        for left, right in PAIRS:
            crossed, lower, saved, ratios = 0, 0, [], []
            for i in range(1, 6):
                def values(name, key):
                    return [table[i, kind, name + s][key] for s in ("", "2")]

                a, b = values(left, "cpu"), values(right, "cpu")
                crossed += gates(a, b)
                lower += max(a) < min(b)
                ratios.extend(x / y for x, y in zip(a, b))
                saved.extend(y - x for x, y in zip(values(left, "allocated"), values(right, "allocated")))
            print(left, "/", right, "CPU %", round(100 * float(median(ratios) - 1), 2),
                  "lower", lower, "crossed", crossed, "B saved",
                  [round(float(f(saved)), 2) for f in (min, median, max)])


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    controls((folder / "controls.txt").read_text().splitlines())
    report(replay(map(json.loads, (folder / "trials.jsonl").read_text().splitlines())))
