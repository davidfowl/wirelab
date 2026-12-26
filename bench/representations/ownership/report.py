"""Validate the balanced comparison and print allocated bytes and paired process CPU."""
import csv
from pathlib import Path
from statistics import median
import sys

from .run import variants, orders

CASES = {
    "client": (("fixed", 1), ("reason4096", 1), ("chunked0", 1), ("chunked1", 1), ("chunked4", 1)),
    "server": (("empty", 64), ("fixed3", 1), ("fixed3", 64), ("fixed4096", 1),
               ("split3", 1), ("chunked3", 64), ("retained3", 64)),
    "upload": (("fixed1024", 1), ("chunked8180", 1), ("chunked8181", 1)),
}


def samples(rows, first=False):
    expected = {(role, cycle, i, name, case, batch)
                for role, builds in variants(first).items() for cycle, order in enumerate(orders(builds))
                for i, name in enumerate(order) for case, batch in CASES[role]}
    result = {}
    for row in rows:
        role, case, name = row["role"], row["case"], row["build"]
        cycle, i, batch, count = (int(row[k]) for k in ("round", "order", "batch", "count"))
        key = role, cycle, i, name, case, batch
        if key not in expected or count != 16384:
            raise ValueError(key)
        expected.remove(key)
        values = [int(row[k]) / count for k in ("allocated", "cpu_ns", "wall_ns")]
        if min(values) <= 0:
            raise ValueError(values)
        result[role, case, batch, name, cycle] = values
    if expected:
        raise ValueError("missing measurement")
    return result


def report(data, first=False):
    yield "side case batch build B/op CPU-ns/op paired-% control-abs-% wins"
    for role, builds in variants(first).items():
        for case, batch in CASES[role]:
            def series(name, index):
                return [data[role, case, batch, name, i][index] for i in range(2 * len(builds))]
            base = series("before", 1)
            noise = median(abs(b / a - 1) * 100 for a, b in zip(base, series("copy", 1)))
            for name in builds:
                if name == "copy":
                    continue
                cpu = series(name, 1)
                cost = median(series(name, 0))
                diffs = [(b / a - 1) * 100 for a, b in zip(base, cpu)]
                wins = sum(x < 0 for x in diffs)
                yield (f"{role} {case} {batch} {name} {cost:g} {median(cpu):.1f} "
                       f"{median(diffs):+.1f} {noise:.1f} {wins}/{len(cpu)}")


if __name__ == "__main__":
    path = Path(sys.argv[1])
    first = path.name == "first.csv"
    with path.open() as file:
        for line in report(samples(csv.DictReader(file), first), first):
            print(line)
