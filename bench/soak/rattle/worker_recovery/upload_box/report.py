"""Replay the native diagnostic. Each counter snapshot belongs to one process."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

STARTS = 3
GAPS = (10, 40, 75, 150)
CASES = ("single", "burst", "fixed")
UPLOADS = {"single": 1, "burst": 8, "fixed": 8, "contended": 8}


def schedule(start, contended=False):
    yield "get"
    yield "paused"
    if contended:
        yield from ("contended",) * 3
        return
    for i in range(len(CASES)):
        at = (start + i) % len(CASES)
        yield from CASES[at:] + CASES[:at]


def check(row, previous, uploads):
    if len(row) != 5 or any(type(x) is not int or x < 0 for x in row):
        raise ValueError("invalid counters")
    size, boxes, first, repeat, last = row
    if not size or size != previous[0] or boxes != first + repeat:
        raise ValueError("inconsistent upload layout or box count")
    if any(x < y for x, y in zip(row[1:4], previous[1:4])):
        raise ValueError("counter decreased")
    if first - previous[2] > uploads or (repeat > previous[3] and first == previous[2]):
        raise ValueError("invalid first park count")
    if last >= 4 << 20 or (boxes == previous[1] and last != previous[4]):
        raise ValueError("invalid partial length")


def validate(data, contended=False):
    starts = data["starts"]
    if len(starts) != STARTS or not re.fullmatch(r"[0-9a-f]{64}", data["sha256"]):
        raise ValueError("wrong number of starts or invalid digest")
    size = starts[0][0]["counters"][0]
    totals = []
    for start, samples in enumerate(starts):
        counts = {case: Counter() for case in (("contended",) if contended else CASES)}
        previous = [size, 0, 0, 0, 0]
        for case, sample in zip(schedule(start, contended), samples, strict=True):
            if sample["case"] != case:
                raise ValueError("wrong workload order")
            row, stops = sample["counters"], sample["stops"]
            check(row, previous, UPLOADS.get(case, int(case == "paused")))
            if case == "paused":
                a, b = stops
                for step in (a, b):
                    check(step, previous, 1)
                if a[4] != 16384 or b[4] != 32768 or a[2] != 1 or b[2] != 1:
                    raise ValueError("expected two observed body positions")
                if not a[3] < b[3] <= row[3]:
                    raise ValueError("missing repeat park")
            elif stops:
                raise ValueError("unexpected pause")
            elif case != "get":
                counts[case].update(uploads=UPLOADS[case], first=row[2] - previous[2],
                                    repeats=row[3] - previous[3])
            previous = row
        totals.append(counts)
    return size, totals


def pace_order(start):
    return GAPS[start:] + GAPS[:start]


def validate_paced(data):
    if len(data["starts"]) != len(GAPS) or not re.fullmatch(r"[0-9a-f]{64}", data["sha256"]):
        raise ValueError("incorrect paced start count or digest")
    size = data["starts"][0][0]["counters"][0]
    totals = {gap: Counter() for gap in GAPS}
    for i, samples in enumerate(data["starts"]):
        prev = [size, 0, 0, 0, 0]
        for gap, sample in zip(pace_order(i), samples, strict=True):
            row = sample["counters"]
            if sample["gap_ms"] != gap:
                raise ValueError("paced order")
            check(row, prev, 1)
            if row[4] >= 65536:
                raise ValueError("paced position")
            totals[gap].update(uploads=1, first=row[2] - prev[2], repeats=row[3] - prev[3])
            prev = row
    return size, totals


def replay(root=Path(__file__).parent):
    data = json.loads((root / "events.json").read_text())
    other = json.loads((root / "contended.json").read_text())
    size, runs = validate(data)
    second, more = validate(other, True)
    paced = json.loads((root / "paired_gaps.json").read_text())
    third, gaps = validate_paced(paced)
    if size != second or size != third or not data["sha256"] == other["sha256"] == paced["sha256"]:
        raise ValueError("different builds")
    return size, [a | b for a, b in zip(runs, more, strict=True)], gaps


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path(__file__).parent)
    size, runs, gaps = replay(parser.parse_args().root)
    print(f"{size} B per Upload")
    for case in UPLOADS:
        results = [run[case] for run in runs]
        total = sum(results, Counter())
        print(case, total["uploads"], "uploads,", total["first"], "parked at least once,",
              [row["repeats"] for row in results], "repeat parks per start,",
              total["repeats"] * size, "B requested by repeats")
    for gap, total in gaps.items():
        print(gap, "ms between writes,", total["uploads"], "uploads,", total["first"], "first parks,",
              total["repeats"], "repeat parks,", total["repeats"] * size, "B requested by repeats")
