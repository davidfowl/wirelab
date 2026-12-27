"""Replay fixed-length producer costs by response size and matched round."""
import argparse
import csv
from math import isfinite
from pathlib import Path
from statistics import median

from .....idle_buffers.capacity.run import MEASURE, PEERS, SIZES
from ...report import report
from .measure import order

HEADER = ("round,size,position,mode,requests,new_connections,final_sweep,cpu_ns,wall_ns,"
          "p50_us,p99_us,allocated,gen0,gen2,pss_kib,rss_kib").split(",")


def read(lines):
    rows = csv.reader(lines, strict=True)
    if next(rows, None) != HEADER:
        raise ValueError("wrong cost header")
    data = {size: {mode: [] for mode in ("default", "repeat", "success", "both")} for size in SIZES}
    for row, key in zip(rows, order(), strict=True):
        if row[:4] != list(map(str, key)):
            raise ValueError(f"expected launch {key}")
        if row[4:7] != [str(MEASURE), "0", str(PEERS)]:
            raise ValueError(f"{key} missing requests, reconnect or incomplete sweep")
        cpu, wall = map(int, row[7:9])
        p50, p99 = map(float, row[9:11])
        allocated, gen0, gen2, pss, rss = map(int, row[11:])
        if min(cpu, wall, allocated, pss, rss) <= 0 or not 0 < p50 <= p99 or not isfinite(p99):
            raise ValueError(f"{key} invalid measurement")
        if not 0 <= gen2 <= gen0:
            raise ValueError(f"{key} invalid collection counts")
        _, size, _, mode = key
        data[size][mode].append(dict(cpu=cpu / MEASURE / 1000, rps=1e9 * MEASURE / wall,
                                     p50=p50, p99=p99, alloc=allocated / MEASURE,
                                     pss=pss / 1024, rss=rss / 1024))
    return data


def compare(data, field):
    changes = [100 * (both[field] / success[field] - 1)
               for success, both in zip(data["success"], data["both"], strict=True)]
    return median(changes), min(changes), max(changes), sum(c < 0 for c in changes)


def replay(lines):
    for size, data in read(lines).items():
        print(f"Fixed-length producer, {size} bytes")
        report(data)
        for field in ("cpu", "p99", "alloc"):
            middle, low, high, wins = compare(data, field)
            print(f"{field} both vs success median {middle:+.2f}% "
                  f"[{low:+.2f}%..{high:+.2f}%], lower in {wins}/{len(data['both'])}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=Path(__file__).with_name("cost.csv"))
    with parser.parse_args().path.open(newline="") as samples:
        replay(samples)
