"""Check all socket runs and compare each change against both defaults."""
import argparse
import csv
import gzip
import json
from math import isfinite
from pathlib import Path
from statistics import median

from ...idle_buffers.capacity.run import MEASURE, PEERS
from ...idle_buffers.input.adaptive.latency.report import measured, percentile, summarize
from .run import MODES, modes, schedule


def expected(handoff=False):
    for number, group in enumerate(schedule(handoff), 1):
        for position, mode in enumerate(group, 1):
            yield number, position, mode


def plain(lines, handoff=False):
    results = {mode: [] for mode in modes(handoff)}
    for row, key in zip(csv.DictReader(lines), expected(handoff), strict=True):
        if (int(row["round"]), int(row["position"]), row["mode"]) != key:
            raise ValueError("wrong launch")
        if (int(row["requests"]), int(row["new_connections"]), int(row["final_sweep"])) != (MEASURE, 0, PEERS):
            raise ValueError("missing requests, reconnect or incomplete sweep")
        data = dict(cpu=int(row["cpu_ns"]) / MEASURE / 1000, rps=1e9 * MEASURE / int(row["wall_ns"]),
                    p50=float(row["p50_us"]), p99=float(row["p99_us"]), alloc=int(row["allocated"]) / MEASURE,
                    pss=int(row["pss_kib"]) / 1024, rss=int(row["rss_kib"]) / 1024)
        if not all(isfinite(n) and n > 0 for n in data.values()) or data["p50"] > data["p99"]:
            raise ValueError("bad measurement")
        if not 0 <= int(row["gen2"]) <= int(row["gen0"]):
            raise ValueError("bad collection counts")
        results[key[2]].append(data)
    return results


def intervals(turns, width):
    # For each leg the unknown offset is constant within a launch.
    # A common shift preserves rank, so the same bounds apply to p99.
    stats = summarize(turns, width)
    before = percentile([t.gap for t in turns], 99)
    after = percentile([t.outside - t.gap for t in turns], 99)
    return dict(p99=stats["elapsed99"], setup99=stats["setup99"],
                before_lo=before / 1000, before_hi=(before + width) / 1000,
                prewrite99=stats["prewrite99"], after_lo=(after - width) / 1000,
                after_hi=after / 1000, early_share_lo=stats["to_read_lo"],
                early_share_hi=stats["to_read_hi"], middle_share=stats["share"])


def timed(lines):
    results = {mode: [] for mode in MODES}
    for line, key in zip(lines, expected(), strict=True):
        number, position, mode, peers = json.loads(line)
        if type(number) is not int or type(position) is not int or (number, position, mode) != key:
            raise ValueError("wrong launch")
        results[mode].append(intervals(*measured(peers, split=True)))
    return results


def report(data):
    print("Medians by launch. Times in µs, allocations in B/GET, PSS and RSS in MiB, shares in %.")
    print("metric", *data)
    for field in data["default"][0]:
        print(field, *(f"{median(t[field] for t in series):.2f}" for series in data.values()))
    for field in ("cpu", "p50", "p99"):
        if field not in data["default"][0]:
            continue
        a, b, *rest = [[row[field] for row in series] for series in data.values()]
        for mode, values in zip(tuple(data)[2:], rest, strict=True):
            changes = [100 * (2 * v / (left + right) - 1) for left, right, v in zip(a, b, values)]
            wins = sum(v < min(left, right) for left, right, v in zip(a, b, values))
            print(f"{field} {mode} vs midpoint {median(changes):+.1f}% "
                  f"[{min(changes):+.1f}..{max(changes):+.1f}], below both {wins}/{len(a)}")
        print(f"{field} largest default ratio {max(max(x,y)/min(x,y) for x,y in zip(a,b)):.2f}x")
    if "before_hi" in data["default"][0]:
        for mode in ("nospin", "inline"):
            for leg in ("before", "after"):
                wins = sum(row[leg + "_hi"] < min(a[leg + "_lo"], b[leg + "_lo"])
                           for row, a, b in zip(data[mode], data["default"], data["repeat"]))
                print(mode, leg, "p99 upper below both default lower bounds", wins)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", nargs="?", type=Path, default=Path(__file__).parent)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--handoff", action="store_true")
    group.add_argument("--timed", action="store_true")
    args = parser.parse_args()
    if args.timed:
        with gzip.open(args.work / "timed.jsonl.gz", "rt") as archive:
            report(timed(archive))
    else:
        name = "handoff.csv" if args.handoff else "plain.csv"
        with (args.work / name).open() as rows:
            report(plain(rows, args.handoff))
