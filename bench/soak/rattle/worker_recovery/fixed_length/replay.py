"""Replay paired builds, preserving the different observation methods."""
import argparse
from pathlib import Path

from ..burst.replay import replay
from ..report import read, require
from .measure import CASES, ORDERS


def compare(series):
    hashes = {}
    require(set(series) == set(ORDERS), "missing observation mode")
    for mode, order in ORDERS.items():
        attempts, samples = series[mode]
        rows = replay(attempts, samples, work_plan=CASES, order=order, sampled=mode == "sampled")
        offset = 0
        for attempt, row in zip(attempts, rows, strict=True):
            digest = attempt["sha256"]
            require(hashes.setdefault(row["build"], digest) == digest, "binary changed between modes")
            end = offset + CASES[row["work"]][1]
            periods = samples[offset:end]
            offset = end
            for period in periods:
                require({"driver_ns", "queued_ns"} <= period.keys(), "missing scheduler counters")
            clocks = {key: round(sum(p[key + "_ns"] for p in periods) / 1e6, 3)
                      for key in ("active", "server_cpu", "client_cpu", "driver", "queued")}
            yield dict(mode=mode, **row, **{k + "_ms": v for k, v in clocks.items()})


def load(folder):
    return {mode: (list(read(folder / mode, "attempts.csv")), list(read(folder / mode, "samples.csv")))
            for mode in ORDERS}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    rows = list(compare(load(parser.parse_args().folder)))
    print(*rows[0])
    for row in rows:
        print(*row.values())
    print("Trials with a recorded miss", sum(bool(r["misses"] or r["over"]) for r in rows), "of", len(rows))
