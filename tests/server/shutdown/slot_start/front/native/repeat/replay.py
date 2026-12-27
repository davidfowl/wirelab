"""Check every listener, then compare independent process medians by rotation."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median

from ...cold.replay import check_listener
from ...placement import direction
from ..capture import FILES
from .capture import CYCLES, WARMUPS, order


def process(row, point, *, queues=(1, 128), counters=True, peak_errors=None):
    if (tuple(row["point"]) != point or type(row["point"][0]) is not int
            or row["jit"] is not (point[2] == "jit")
            or row["serverGC"] is not True or row["runtime"] != "11.0.1"):
        raise ValueError("wrong launch, runtime or collector")
    closed = 0
    peak = 0
    for batch, queued in zip(row["batches"], queues, strict=True):
        if (type(batch["queued"]) is not int or batch["queued"] != queued
                or len(batch["warmups"]) != WARMUPS or len(batch["measured"]) != CYCLES):
            raise ValueError("wrong queue or launch count")
        totals = {k: batch[k] for k in ("cpu", "client", "allocated", "rss", "peak")}
        if (any(type(v) is not int or v <= 0 for v in totals.values())
                or totals["rss"] > totals["peak"]):
            raise ValueError("invalid process totals")
        if peak > totals["peak"]:
            if peak_errors is None:
                raise ValueError("invalid process totals")
            peak_errors.append((peak, totals["peak"]))
        peak = totals["peak"]
        samples = []
        for t, reader in zip(batch["warmups"] + batch["measured"], batch["reader"], strict=True):
            check_listener(t, queued)
            if t["offer"] < closed:
                raise ValueError("overlapping listener lifetimes")
            closed = t["closed"]
            sample = dict(reply=t["reply"] - t["start"], last=t["last"] - t["start"],
                          front=t["front"] - t["start"], wait=t["reply"] - t["send"],
                          launch=t["returned"] - t["start"], join=t["joined"] - t["done"])
            if not counters:
                if reader is not None:
                    raise ValueError("unexpected reader counters")
            else:
                if not isinstance(reader, list) or len(reader) != 3:
                    raise ValueError("missing reader counters")
                cpu, wait, elapsed = reader
                if (any(type(v) is not int or v < 0 for v in reader)
                        or not 0 < elapsed <= t["sent"] - t["armed"]):
                    raise ValueError("invalid reader clock")
                sample.update(reader_cpu=cpu, runnable=wait, excess=max(0, cpu + wait - elapsed))
            samples.append(sample)
        measured = samples[WARMUPS:]
        stats = {k: median(t[k] for t in measured) for k in measured[0]}
        for key in ("reply", "last"):
            stats[key + "_p95"] = sorted(t[key] for t in measured)[23]
        if counters:
            stats["over"] = sum(bool(t["excess"]) for t in measured)
        stats["pairs"] = [(t["reply"], t["last"]) for t in measured]
        yield queued, totals | stats, [(t["start"], t["joined"]) for t in batch["warmups"] + batch["measured"]]


def checked(rows, smoke=False):
    seen = set()
    pins = None
    schedule, rows = list(order(smoke)), list(rows)
    if len(rows) != len(schedule):
        raise ValueError("process count")
    for row, point in zip(rows, schedule, strict=True):
        if pins is None:
            pins = row["hashes"]
            if (set(pins) != set(FILES) or len(set(pins.values())) != len(FILES)
                    or not all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values())):
                raise ValueError("invalid build identities")
        if row["hashes"] != pins:
            raise ValueError("build changed")
        for queued, values, stamps in process(row, point):
            if seen.intersection(stamps):
                raise ValueError("duplicate listener series")
            seen.update(stamps)
            yield (queued, point[1], point[2], values)


def triples(rows):
    for start in range(0, len(rows), 3):
        group = rows[start:start + 3]
        x, = [m for _, _, mode, m in group if mode == "aot"]
        a, b = [m for _, _, mode, m in group if mode == "jit"]
        yield {key: (x[key], a[key], b[key]) for key in x if key != "pairs"} | {"pairs": x["pairs"]}


def decision(values):
    return {"later": "lower", "earlier": "higher", "unclear": "unclear"}[direction(*values)]


def together(group):
    """Count native cycles that beat both control medians on both clocks."""
    _, ra, rb = group["reply"]
    _, la, lb = group["last"]
    return sum(decision((r, ra, rb)) == decision((l, la, lb)) == "lower"
               for r, l in group["pairs"])


def report(rows, smoke=False):
    data = list(checked(rows, smoke))
    print("queue reader metric unit jit aot lower higher unclear")
    for count in (1, 128):
        for reader in ("overlap", "separate"):
            subset = [r for r in data if r[:2] == (count, reader)]
            comparisons = list(triples(subset))
            for key in subset[0][3]:
                if key in ("over", "excess", "pairs"):
                    continue
                if key in ("cpu", "client"):
                    unit, divisor = "ms/launch", CYCLES * 10**6
                elif key == "allocated":
                    unit, divisor = "bytes/launch", CYCLES
                elif key in ("rss", "peak"):
                    unit, divisor = "KiB", 1024
                else:
                    unit, divisor = "us", 1000
                x = median(c[key][0] for c in comparisons)
                base = median(v for c in comparisons for v in c[key][1:])
                votes = Counter(decision(c[key]) for c in comparisons)
                print(count, reader, key, unit, round(base/divisor, 3), round(x/divisor, 3),
                      votes["lower"], votes["higher"], votes["unclear"])
            print(count, reader, "joint", sum(all(decision(c[k]) == "lower" for k in ("reply", "last"))
                                              for c in comparisons), "of", len(comparisons))
            print(count, reader, "cycles beating both", *(together(c) for c in comparisons))
    print("reader accounting over bracket", sum(r[3]["over"] for r in data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?", default=Path(__file__).with_name("cycles.jsonl"))
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    with args.archive.open() as stream:
        report(map(json.loads, stream), args.smoke)
