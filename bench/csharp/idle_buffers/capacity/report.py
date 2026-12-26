"""Require every balanced block before comparing the candidate to both controls."""
import argparse
import csv
from itertools import permutations
from math import isfinite
from pathlib import Path
from statistics import median

from .run import CANDIDATES, MEASURE, PEERS, SIZES, builds


def read(rows, *, original=False, candidate="grow"):
    kinds = builds(candidate)
    if original and candidate != "grow":
        raise ValueError("only the initial writer run omitted the final sweep")
    blocks = {}
    for row in csv.DictReader(rows):
        size, number, position = (int(row[key]) for key in ("size", "round", "position"))
        kind = row["kind"]
        block = blocks.setdefault((size, number), {})
        if size not in SIZES or kind not in kinds or kind in block:
            raise ValueError("unexpected or duplicate trial")
        if int(row["requests"]) != MEASURE or int(row["new_connections"]) != 0:
            raise ValueError("lost requests or reconnected")
        if original and "final_sweep" in row:
            raise ValueError("this is not the original format")
        if not original and int(row.get("final_sweep", 0)) != PEERS:
            raise ValueError("missing final sweep")
        values = {k: int(row[k]) for k in ("cpu_ns", "wall_ns", "allocated", "pss_kib", "rss_kib")}
        p50, p99 = float(row["p50_us"]), float(row["p99_us"])
        if min(values.values()) <= 0 or not 0 < p50 <= p99 or not isfinite(p99):
            raise ValueError("invalid measurement")
        if not 0 <= int(row["gen2"]) <= int(row["gen0"]):
            raise ValueError("invalid collection counts")
        block[kind] = dict(position=position, cpu=values["cpu_ns"]/MEASURE/1000,
                           rps=1e9*MEASURE/values["wall_ns"], p50=p50/1000, p99=p99/1000,
                           alloc=values["allocated"]/MEASURE, pss=values["pss_kib"]/1024)
    orders = set(permutations(kinds))
    expected = {(size, i) for size in SIZES for i in range(1, len(orders)+1)}
    if set(blocks) != expected:
        raise ValueError("incomplete rounds")
    for size in SIZES:
        seen = set()
        for s, i in sorted(blocks):
            if size != s:
                continue
            positions = {v["position"]: k for k, v in blocks[s, i].items()}
            if set(positions) != {1, 2, 3}:
                raise ValueError("missing launch")
            seen.add(tuple(positions[k] for k in (1, 2, 3)))
        if seen != orders:
            raise ValueError("unbalanced launch order")
    return blocks


def report(blocks, *, candidate="grow"):
    kinds = builds(candidate)
    print("size build CPU us/GET, GET/s, p50 ms, p99 ms, allocated B/GET, PSS MiB")
    for size in SIZES:
        pairs = [v for (s, _), v in blocks.items() if s == size]
        for kind in kinds:
            print(size, kind, *(f"{median(p[kind][k] for p in pairs):.2f}"
                                for k in ("cpu", "rps", "p50", "p99", "alloc", "pss")))
        for metric in ("cpu", "pss", "p50", "p99"):
            changes = [100*(p[candidate][metric]/median([p["stock"][metric], p["repeat"][metric]])-1)
                       for p in pairs]
            above = sum(p[candidate][metric] > max(p["stock"][metric], p["repeat"][metric]) for p in pairs)
            below = sum(p[candidate][metric] < min(p["stock"][metric], p["repeat"][metric]) for p in pairs)
            print(metric, f"vs control midpoint {median(changes):+.1f}% "
                  f"[{min(changes):+.1f}..{max(changes):+.1f}] above both {above}, below both {below}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--original", action="store_true", help="read the earlier run without a final sweep")
    parser.add_argument("--candidate", choices=CANDIDATES, default="grow")
    args = parser.parse_args()
    with args.path.open() as stream:
        report(read(stream, original=args.original, candidate=args.candidate), candidate=args.candidate)
