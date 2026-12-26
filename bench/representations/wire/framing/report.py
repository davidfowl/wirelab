"""Validate the schedule, iteration counts, returned values and CPU samples."""
import csv
from pathlib import Path
from statistics import median
import sys

CHUNK = ("RequestChunk", "SearchChunk", "OnceChunk")
LINE = ("OriginalLine", "LiteralLine")
CASES = {"last": 0, "three": 3, "block": 4096, "limit": 16777216,
         "padded": 6, "root": 4, "echo": 9, "query": 11}


def check(rows):
    rows = iter(rows)
    for name, expected in CASES.items():
        methods = LINE if name in ("root", "echo", "query") else CHUNK
        count = 131072 if methods == LINE else (512 if name == "padded" else 262144)
        cpu = {m: [] for m in methods}
        memory = {m: set() for m in methods}
        for rnd in range(12):
            for pos in range(len(methods)):
                method = (methods if rnd < 6 else methods[::-1])[(rnd + pos) % len(methods)]
                r = next(rows, None)
                if not r or (r["case"], r["round"], r["order"], r["method"]) != (name, str(rnd), str(pos), method):
                    raise ValueError("incomplete or misordered samples")
                if int(r["n"]) != count or int(r["checksum"]) != expected * count:
                    raise ValueError("checksum or count")
                elapsed = int(r["cpu_ticks"]) * 100
                allocated = int(r["bytes"])
                if elapsed <= 0 or allocated < 0:
                    raise ValueError("invalid observation")
                cpu[method].append(elapsed / count)
                memory[method].add(allocated / count)
        for method, samples in cpu.items():
            size, = memory[method]
            changes = [100 * (b / a - 1) for a, b in zip(cpu[methods[0]], samples, strict=True)]
            yield name, method, round(median(samples), 2), size, round(median(changes), 1), sum(x < 0 for x in changes)
    if next(rows, None) is not None:
        raise ValueError("unexpected trailing row")


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
    for series in ("first", "repeat"):
        print(series, "method ns/op bytes/op paired_percent wins")
        with (root / (series + ".csv")).open() as raw:
            for result in check(csv.DictReader(raw)):
                print(*result)
