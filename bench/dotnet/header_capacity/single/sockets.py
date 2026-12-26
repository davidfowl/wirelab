"""Report paired loopback results for the singleton field capacity experiment."""
import argparse
import csv
from fractions import Fraction
from pathlib import Path
from statistics import median

from bench.paired.run import PER_CONNECTION
from bench.paired.tail import read_pairs

TRIALS = 8
COLUMNS = ("lanes,body_bytes,trial,server,warmup,requests,cpu_ns,allocated_bytes,"
           "wall_ns,peak_kib,p50_ns,p99_ns").split(",")


def summarize(pairs, requests):
    # Compare within a trial before taking medians. Keep the 5% boundary exact.
    def changes(key):
        return [Fraction(100 * (b[key] - a[key]), a[key]) for a, b in pairs]

    cpu, wall, tail = map(changes, ("cpu_ns", "wall_ns", "p99_ns"))
    saved = [(a["allocated_bytes"] - b["allocated_bytes"]) / requests for a, b in pairs]
    both = sum(c > 0 and w > 0 for c, w in zip(cpu, wall))
    higher = sum(t > 0 for t in tail)
    flags = []
    if min(median(cpu), median(wall)) > 5 and both >= 7:
        flags.append("CPU+wall")
    if median(tail) > 5 and higher >= 7:
        flags.append("p99")
    return dict(cpu=float(median(cpu)), wall=float(median(wall)), p99=float(median(tail)),
                cpu_up=sum(c > 0 for c in cpu), wall_up=sum(w > 0 for w in wall),
                both_up=both, p99_up=higher, saved=median(saved), fewer=sum(s > 0 for s in saved),
                flags=", ".join(flags) or "—")


def capture(path):
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"unexpected columns in {path}")
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError(f"incomplete or extra fields in {path}")
    warmup, requests, groups = read_pairs(rows)
    if (warmup, requests) != (32 * PER_CONNECTION, 64 * PER_CONNECTION):
        raise ValueError(f"wrong connection counts in {path}")
    indexed = {(int(r["lanes"]), int(r["body_bytes"]), int(r["trial"]), r["server"]):
               {k: int(v) for k, v in r.items() if k != "server"} for r in rows}
    for (lanes, size), trials in groups.items():
        if len(trials) != TRIALS:
            raise ValueError(f"expected eight pairs per workload in {path}")
        pairs = [(indexed[lanes, size, t.trial, "before"], indexed[lanes, size, t.trial, "after"])
                 for t in trials]
        yield dict(run=path.stem.upper(), lanes=lanes, size=size, **summarize(pairs, requests))


def report(folder: Path):
    rows = [row for name in ("aa.csv", "ab.csv") for row in capture(folder / name)]
    print("Median paired changes relative to before. Counts are out of eight pairs. "
          "Positive savings mean fewer allocated bytes per GET.\n")
    print("| Run | Lanes | Body B | CPU | Wall | p99 | CPU up | Wall up | Both up | "
          "p99 up | B/GET saved | Fewer | Investigate |")
    print("| --- |" + " ---: |" * 11 + " --- |")
    for row in rows:
        print(("| {run} | {lanes} | {size} | {cpu:+.2f}% | {wall:+.2f}% | {p99:+.2f}% | "
               "{cpu_up} | {wall_up} | {both_up} | {p99_up} | {saved:+.2f} | {fewer} | {flags} |")
              .format(**row))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    report(parser.parse_args().folder)
