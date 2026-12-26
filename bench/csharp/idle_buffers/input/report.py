"""Reject missing launches and impossible clocks before summarizing each burst."""
import argparse
import csv
from itertools import permutations
from pathlib import Path
from statistics import median

from .burst import CLOCKS, PEERS, builds

SCALES = dict(cpu_ns=1000*PEERS, allocated=PEERS, before_pss=1024, after_pss=1024,
              before_hwm=1024, after_hwm=1024, lag99=1e6, exchange99=1e6, finish99=1e6, finish_max=1e6)


def read(lines, *, candidate="wait"):
    kinds = builds(candidate)
    rows = {}
    for fields in csv.DictReader(lines):
        kind = fields.pop("kind")
        row = {k: int(v) for k, v in fields.items()}
        block = rows.setdefault(row["round"], {})
        if kind not in kinds or kind in block:
            raise ValueError("unknown or repeated server")
        if row["requests"] != PEERS or row["final_sweep"] != PEERS:
            raise ValueError("incomplete burst or socket sweep")
        if (any(row[k] <= 0 for k in SCALES) or row["after_hwm"] < row["before_hwm"]
                or not 0 <= row["gen2"] <= row["gen0"]):
            raise ValueError("invalid resource counter")
        for p99, peak in zip(CLOCKS[::2], CLOCKS[1::2]):
            if not 0 < row[p99] <= row[peak]:
                raise ValueError("invalid percentile")
        # Each finish includes both intervals on that peer. Their
        # maxima can be on different peers, as can their percentiles.
        for suffix in ("99", "_max"):
            if max(row["lag" + suffix], row["exchange" + suffix]) > row["finish" + suffix]:
                raise ValueError("finish precedes its components")
        if row["finish_max"] > row["lag_max"] + row["exchange_max"]:
            raise ValueError("impossible last completion")
        # Burst.lean. The sum of two p99 values is not an upper bound.
        if row["finish99"] > min(row["lag99"] + row["exchange_max"],
                                 row["exchange99"] + row["lag_max"]):
            raise ValueError("impossible completion percentile")
        block[kind] = row
    expected = set(permutations(kinds))
    if set(rows) != set(range(1, len(expected)+1)):
        raise ValueError("incomplete rounds")
    orders = set()
    for block in rows.values():
        order = {r["position"]: k for k, r in block.items()}
        if set(order) != {1, 2, 3}:
            raise ValueError("incomplete order")
        orders.add(tuple(order[i] for i in (1, 2, 3)))
    if orders != expected:
        raise ValueError("unbalanced launch orders")
    return list(rows.values())


def report(rows, *, candidate="wait"):
    kinds = builds(candidate)
    print(f"metric (µs/GET, B/GET, MiB, ms), stock, repeat, {candidate}, paired change, below both")
    for key, divisor in SCALES.items():
        values = [median(r[k][key] for r in rows)/divisor for k in kinds]
        ratios = [r[candidate][key]/median([r["stock"][key], r["repeat"][key]]) for r in rows]
        wins = sum(r[candidate][key] < min(r["stock"][key], r["repeat"][key]) for r in rows)
        print(key, *(f"{v:.2f}" for v in values), f"{median(ratios)-1:+.1%}", wins)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--candidate", choices=("wait", "adaptive"), default="wait")
    args = parser.parse_args()
    with args.path.open() as stream:
        report(read(stream, candidate=args.candidate), candidate=args.candidate)
