"""Check a complete native three-way comparison before summarizing it."""
import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median

from bench.idle_fin.gaps import BUILDS, GAPS_MS, ORDERS, PEERS, schedule


def p99(samples):
    return sorted(samples)[ceil(.99 * len(samples)) - 1] / 1000


def metrics(row, gap=None):
    rounds = [r for r in row["rounds"] if gap is None or gap == r["gap_ms"]]
    total = PEERS * len(rounds)
    return dict(cpu_us=sum(r["cpu_ns"] for r in rounds) / total / 1000,
                switches=sum(r["switches"] for r in rounds) / total,
                latency_p99_us=p99([t for r in rounds for t in r["latency_ns"]]),
                late_p99_us=p99([t for r in rounds for t in r["late_ns"]]),
                rss_kib=row["rss_kib"])


def check(rows):
    expected = [(i, name) for i, order in enumerate(ORDERS) for name in order]
    if [(r["block"], r["build"]) for r in rows] != expected:
        raise ValueError("need all six launch orders")
    builds = {}
    for r in rows:
        if "error" in r:
            raise ValueError(r["error"])
        if any(r[k] != rows[0][k] for k in ("cycles", "client_cpu", "server_cpu")):
            raise ValueError("configuration changed")
        if builds.setdefault(r["build"], r["sha256"]) != r["sha256"]:
            raise ValueError("binary changed")
        if r["cycles"] < 1 or [s["gap_ms"] for s in r["rounds"]] != list(schedule(r["block"], r["cycles"])):
            raise ValueError("incomplete or reordered rounds")
        for s in r["rounds"]:
            for field in ("latency_ns", "late_ns"):
                if len(s[field]) != PEERS or min(s[field]) < 0:
                    raise ValueError("invalid peer samples")
    if len(set(builds.values())) != len(BUILDS):
        raise ValueError("expected distinct binaries")
    return builds


def report(paths):
    hashes = None
    for path in paths:
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        builds = check(rows)
        if hashes and builds != hashes:
            raise ValueError("comparison binaries differ across runs")
        hashes = builds
        print(path, "client", rows[0]["client_cpu"], "server", rows[0]["server_cpu"])
        print("gap_ms build", *metrics(rows[0]))
        for gap in (None, *GAPS_MS):
            group = {b: [metrics(r, gap) for r in rows if r["build"] == b] for b in BUILDS}
            for name, trials in group.items():
                print(gap if gap is not None else "all", name,
                      *(round(median(t[k] for t in trials), 3) for k in trials[0]))
            if gap is None:
                for baseline in ("original", "poll"):
                    pairs = list(zip(group[baseline], group["short"], strict=True))
                    print("higher on short vs", baseline,
                          *(sum(b[k] > a[k] for a, b in pairs) for k in group["short"][0]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    report(parser.parse_args().paths)
