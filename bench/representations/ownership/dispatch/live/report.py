"""Check schedule, collection boundaries and pool samples. Report bytes per held write."""
import csv
from pathlib import Path
from statistics import median
import sys

from .run import CASES, HEAP, PHASES, POOL, SIZES, schedule


def read(path, fields):
    with path.open(newline="") as source:
        reader = csv.reader(source)
        if next(reader, None) != list(fields):
            raise ValueError(path)
        return list(reader)


def checked(rows, mode):
    fields = HEAP if mode == "heap" else POOL
    phases = PHASES if mode == "heap" else (None,)
    expected = ((key, phase) for key in schedule(mode) for phase in phases)
    for (key, phase), row in zip(expected, rows, strict=True):
        prefix = [*map(str, key)]
        if phase is not None:
            prefix.append(phase)
        if len(row) != len(fields) or row[:len(prefix)] != prefix:
            raise ValueError((key, row))
        values = tuple(map(int, row[len(prefix):]))
        if min(values) < 0:
            raise ValueError(row)
        yield key, phase, values


def heap(rows):
    live = {}
    for (case, n, rnd, _, build), phase, values in checked(rows, "heap"):
        index, managed, size, fragmented, committed = values
        if index < 2 or not managed or not fragmented < size <= committed:
            raise ValueError(values)
        if phase == "ready":
            base = size - fragmented
            previous = index
            current = []
        else:
            if index < previous + 2:
                raise ValueError("missing full collections")
            previous = index
            current.append(size - fragmented - base)
            if phase == "released":
                live[case, n, rnd, build] = tuple(current)
    return live


def pool(rows):
    for (case, n, _, _, build), _, values in checked(rows, "pool"):
        rents, capacity, held, repeats = values
        if not 0 < held <= capacity or capacity < 8192 * rents or not repeats < rents:
            raise ValueError(values)
        yield case, n, build, rents, capacity, held, repeats


def savings(live, case, n, build, phase=0):
    def change(rnd):
        a, b, t = (live[case, n, rnd, label][phase] for label in ("before", "control", build))
        if build == "control":
            return abs(a - b)
        return (a + b) / 2 - t
    return median(change(rnd) for rnd in range(4)) / (n or 1)


def report(root):
    live = heap(read(root / "heap.csv", HEAP))
    samples = list(pool(read(root / "pool.csv", POOL)))
    print("case n baseline_B control_gap_B direct_saved_B reuse_saved_B reuse_released_saved_B pool_B(before,direct,reuse)")
    for case in CASES:
        for n in SIZES:
            base = median(live[case, n, r, b][0] for r in range(4) for b in ("before", "control")) / n
            deltas = [savings(live, case, n, b) for b in ("control", "direct", "reuse")]
            rentals = [held / n for c, count, _, _, _, held, _ in samples if (c, count) == (case, n)]
            print(case, n, base, *deltas, savings(live, case, n, "reuse", 1), rentals)
    print("zero-dispatch held delta range (total B)", min(v[0] for k, v in live.items() if k[1] == 0),
          max(v[0] for k, v in live.items() if k[1] == 0))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent)
