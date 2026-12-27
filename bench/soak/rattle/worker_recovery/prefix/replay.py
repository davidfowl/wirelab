"""Verify the prefix ledger and report both ordinary finite comparisons."""
import csv
import subprocess

from .capture import ARMS, HEADER, HERE, LIMIT, SIZES, compact, expected
from ..report import require
from ..room import replay as room
from ..size_class import capacity, compare, paused


def pins():
    builds = dict(zip(ARMS, (HERE / "sha256").read_text().split(), strict=True))
    require(len(set(builds.values())) == 2, "distinct executables")
    return builds


def records(file, header):
    with (HERE / file).open() as stream:
        reader = csv.reader(stream)
        require(tuple(next(reader)) == header, "header")
        return list(reader)


def ledger(rows):
    order = ((arm, workers, wave, event)
             for arm, slots in zip(ARMS, (0, 2), strict=True)
             for workers in (1, 4) for wave in (0, 1)
             for event in expected(slots, wave))
    for row, (name, count, turn, target) in zip(rows, order, strict=True):
        arm, workers, wave, event, *values = row
        require((arm, int(workers), int(wave)) == (name, count, turn), "run or order")
        require((event, *map(int, values)) == target, "counter or credit")
        lane, free, slots, taken, hits, given, saved, idle = map(int, values)
        require(0 <= idle <= slots and saved == hits + idle, "unaccounted slot")
        require(0 <= taken - given <= 3 - free // LIMIT, "uncovered prefix")


def projection():
    output = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Prefix.lean", *map(str, SIZES)],
        text=True)
    return [tuple(map(int, line.split())) for line in output.splitlines()]


def check_projection(rows, proof):
    lanes = {}
    for row in rows:
        arm, workers, wave, event, lane = row[:5]
        if (wave, event, lane) == ("0", "park", "0"):
            lanes.clear()
        n = 0 if event == "park" else int(lane)
        taken, given, complete = proof[n]
        lanes[wave, lane] = taken, complete if event == "finish" else given
        require(sum(t for t, _ in lanes.values()) == int(row[7]), "Lean takes")
        require(sum(g for _, g in lanes.values()) == int(row[9]), "Lean returns")


def sizes(rows):
    cases = [(mode, n) for mode in (0, 1) for n in compact.LENGTHS]
    for row, key in zip(rows, cases, strict=True):
        mode, n, a, b = map(int, row)
        require((mode, n) == key and a == b, "case and capacity agreement")
        if n <= 8192:
            require((max(8, n) <= a <= min(max(8, 2*n-1), 8192)) if n else a == 0, "small")
        else:
            require(a == (LIMIT if mode and n > 258048 else n), "owned capacity")


def verify():
    hashes = pins()
    rows = records("prefix.csv", HEADER)
    ledger(rows)
    check_projection(rows, projection())
    sizes(records("sizes.csv", ("chunked", "length", *ARMS)))
    for arm in ARMS:
        with (HERE / f"{arm}-standard.csv").open() as stream:
            require(next(stream).split() == ["#", "sha256", paused.archive_pins()["ordinary"],
                                              hashes[arm]], "standard binary")
            rows = csv.reader(stream)
            require(tuple(next(rows)) == capacity.HEADER, "capacity schema")
            capacity.verify(rows)
    trials = room.verify(*room.data(HERE / "turnover"), *hashes.values(), eight=True)
    held = list(compare.verify(HERE / "held", hashes, ARMS))
    return trials, held


if __name__ == "__main__":
    trials, held = verify()
    for r in trials:
        print(*(r[k] for k in ("start", "work", "build", "growth", "cold_miss", "quiet",
                               "peak", "over_plan", "over64", "cpu_us", "p99_ms")))
    compare.summary(held, ARMS)
