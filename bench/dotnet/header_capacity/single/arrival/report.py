"""Replay the four-lane Linux receiver experiment without running a server."""
import argparse
import json
from pathlib import Path
from statistics import median

from ..repeat import schedule
from ..run import verify_builds
from ..sockets import summarize

PHASES = ("pre", "wire", "late", "post")
REQUESTS, WIDTH, LANES = 4096, 64, 4
TAIL = REQUESTS // 100 + 1  # 41st slowest is nearest-rank p99.
MIDDLE_RANK = (REQUESTS // WIDTH * (WIDTH - 2)) // 100 + 1


def check(row):
    for key in ("trial", "lanes", "requests", "cpu_ns", "wall_ns", "allocated_bytes", "peak_kib", "p50_ns", "p99_ns"):
        if type(row.get(key)) is not int or row[key] <= 0:
            raise ValueError(f"invalid {key}")
    p99 = row["p99_ns"]
    if row["lanes"] != LANES or row["requests"] != REQUESTS or row["p50_ns"] > p99:
        raise ValueError("invalid workload or latency")
    phases, tail = row.get("phases"), row.get("tail")
    if not isinstance(phases, dict) or set(phases) != {*PHASES, "middle"}:
        raise ValueError("missing or extra phases")
    if not isinstance(tail, list) or len(tail) != TAIL:
        raise ValueError("expected 41 slowest requests")

    seen, middle = set(), []
    elapsed = [0] * LANES
    previous = (-row["wall_ns"], -1)
    for sample in tail:
        if not isinstance(sample, list) or len(sample) != 6 or any(type(n) is not int or n < 0 for n in sample):
            raise ValueError("invalid index or nanoseconds")
        index, total, *parts = sample
        # capture.details uses a stable sort over lane-major indices.
        if index >= REQUESTS or index in seen or (-total, index) < previous or sum(parts) != total:
            raise ValueError("invalid tail index, order or sum")
        seen.add(index)
        previous = (-total, index)
        elapsed[index // (REQUESTS // LANES)] += total
        if 0 < index % WIDTH < WIDTH - 1:
            middle.append(total)
    if tail[-1][1] != p99 or max(elapsed) > row["wall_ns"]:
        raise ValueError("inconsistent p99 or lane elapsed time")

    for name, ranks in phases.items():
        if (not isinstance(ranks, list) or len(ranks) != 2 or any(type(n) is not int for n in ranks)
                or not 0 <= ranks[0] <= ranks[1]):
            raise ValueError(f"invalid {name} ranks")
        if name == "middle":
            # The 40th slowest middle GET is known only if it appears in the retained tail.
            known = len(middle) >= MIDDLE_RANK
            if (not 0 < ranks[0] <= p99 or (known and ranks[1] != middle[MIDDLE_RANK - 1])
                    or (not known and ranks[1] > p99)):
                raise ValueError("inconsistent middle ranks")
        elif (ranks[0] > row["p50_ns"] or ranks[1] > p99
              or min(sample[2 + PHASES.index(name)] for sample in tail) > ranks[1]):
            raise ValueError(f"inconsistent {name} ranks")


def load(folder):
    verify_builds(*(json.loads((folder / name).read_text()) for name in ("builds.json", "sockets.json")))
    rows = iter(map(json.loads, (folder / "4.jsonl").read_text().splitlines()))
    masks, groups = set(), {"aa": [], "ab": []}
    for trial, comparison, arms in schedule():
        pair = []
        for arm in arms:
            row = next(rows, None)
            if not isinstance(row, dict) or (row.get("trial"), row.get("comparison"), row.get("arm")) != (
                    trial, comparison, arm):
                raise ValueError("missing or reordered process")
            check(row)
            cpus = row.get("client"), row.get("server")
            if any(not isinstance(mask, list) or len(mask) != 2
                   or any(type(c) is not int or c < 0 for c in mask) for mask in cpus):
                raise ValueError("invalid CPU assignment")
            masks.add((*cpus[0], *cpus[1]))
            pair.append(row)
        groups[comparison].append((arms[0] == "before", pair if arms[0] == "before" else pair[::-1]))
    if list(rows) or len(masks) != 1 or len(set(masks.pop())) != 4:
        raise ValueError("extra rows, overlapping or inconsistent CPU masks")
    return groups


def composition(rows):
    # Sum the same requests in numerator and denominator, then take medians across processes.
    shares = []
    first = last = 0
    for row in rows:
        indices, totals, *parts = zip(*row["tail"])
        first += sum(i % WIDTH == 0 for i in indices)
        last += sum(i % WIDTH == WIDTH - 1 for i in indices)
        shares.append([100 * sum(values) / sum(totals) for values in parts])
    return list(map(median, zip(*shares))), (first, len(rows) * TAIL - first - last, last)


def report(folder):
    groups = load(folder)
    for label, trials in groups.items():
        pairs = [pair for _, pair in trials]
        result = summarize(pairs, REQUESTS)
        print(f"{label.upper()}  " + ("CPU {cpu:+.2f}%  wall {wall:+.2f}%  both up {both_up}/8  "
              "p99 {p99:+.2f}%  up {p99_up}/8  saved {saved:.2f} B/GET  flags {flags}").format(**result))
        for first, name in ((True, "first"), (False, "last")):
            subset = [pair for order, pair in trials if order == first]
            print(f"  baseline {name} (4 pairs)  p99 {summarize(subset, REQUESTS)['p99']:+.2f}%")
        for rows in zip(*pairs):
            def med(key):
                return median(row[key] for row in rows)

            print(f"  {rows[0]['arm']} medians  CPU {med('cpu_ns') / REQUESTS / 1000:.2f} us/GET  "
                  f"wall {med('wall_ns') / REQUESTS / 1000:.2f} us/GET  p99 {med('p99_ns') / 1e6:.3f} ms  "
                  f"peak {med('peak_kib') / 1024:.2f} MiB  allocated {med('allocated_bytes') / REQUESTS:.2f} B/GET")
            shares, counts = composition(rows)
            cuts = " ".join(f"{key} {share:.2f}%" for key, share in zip(PHASES, shares))
            middle = median(r["phases"]["middle"][1] for r in rows)
            print(f"  {rows[0]['arm']} median tail shares  {cuts}  first/middle/last {counts}  "
                  f"median middle p99 {middle / 1e6:.3f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    report(parser.parse_args().folder)
