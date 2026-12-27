"""Replay the matched socket runs and the supplied-clock loop separately."""
import csv
from fractions import Fraction as F
import json
from pathlib import Path
import re
from statistics import median
import sys

from .run import (CORE_HASH, FILES, LANES, MEASURE, NAMES, PER_CONNECTION, WARM, schedule)

HERE = Path(__file__).parent


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def positive(n):
    return type(n) is int and n > 0


def replay(rows):
    libraries, hosts, result = {}, set(), {}
    for (index, size, name), row in zip(schedule(), rows, strict=True):
        require((index, size, name) == (row["index"], row["size"], row["name"]), "wrong rotation")
        terminal = name.startswith("kestrel")
        require(row["engine"] == ("Kestrel" if terminal else "C#") and
                row["core"] == (CORE_HASH if terminal else None), "engine")
        pins = row["pins"]
        require(set(pins) == set(FILES) and all(re.fullmatch("[a-f0-9]{64}", v)
                                                 for v in pins.values()), "manifest")
        hosts.add(tuple(pins[k] for k in FILES[:-1]))
        library = pins["Http11.dll"]
        require(libraries.setdefault(name.startswith("shared"), library) == library, "library changed")
        require(len(hosts) == 1, "different host")
        require(row["warm"] == WARM * PER_CONNECTION and row["connections"] == MEASURE, "window")
        wall = row["wall_ns"]
        require(all(positive(x) for x in (wall, row["cpu_ns"], row["allocated"], row["peak_kib"])),
                "missing sample")
        start, end = row["pss_kib"]
        require(0 < min(start, end) <= max(start, end) <= row["peak_kib"], "memory")
        clients = row["clients"]
        require(len(clients) == LANES and all(0 <= a < b <= wall and positive(cpu) and
                count == MEASURE * PER_CONNECTION // LANES for a, b, cpu, count in clients), "client")
        n = sum(c[-1] for c in clients)
        for field, expected in (("all", n), ("fresh", MEASURE), ("reused", n - MEASURE)):
            count, p50, p99, high = row[field]
            require(count == expected and 0 < p50 <= p99 <= high <= wall, "latency")
        for i in (1, 2, 3):
            x, y = sorted([row["fresh"][i], row["reused"][i]])
            require(x <= row["all"][i] <= y and (i < 3 or row["all"][i] == y), "combined ranks")
        result[size, index, name] = dict(
            cpu=F(row["cpu_ns"], n * 1000), allocated=F(row["allocated"], n),
            rate=F(n * 10**9, wall), first=F(row["fresh"][2], 1000),
            reused=F(row["reused"][2], 1000), tail=F(row["all"][2], 1000),
            peak=F(row["peak_kib"], 1024), pss=F(end, 1024),
            client=F(sum(c[2] for c in clients), n * 1000),
            dispatch=F(max(c[0] for c in clients), 1000))
    require(len(set(libraries.values())) == 2, "identical libraries")
    return result


def gates(pair, reference):
    # Conservative separation: the slower shared copy must beat the faster
    # stock copy by more than the repeat spread and at least 10%.
    low, high = min(reference), max(reference)
    return max(pair) * 10 <= 9 * low and low - max(pair) > high - low


def loops(rows):
    samples = [[] for _ in range(4)]
    plan = ((r, (r + k) % 4) for r in range(1, 7) for k in range(4))
    for position, row in zip(plan, rows, strict=True):
        run, slot, n, elapsed, hz, allocated, checksum = map(int, row)
        require((run, slot) == position and n == 200000 and min(elapsed, hz) > 0 and
                allocated >= 0 and checksum == (84 if slot < 2 else 77) * n, "helper loop")
        samples[slot].append((elapsed * 1e9 / (hz * n), allocated / n))
    return [(median(t), median(b)) for t, b in (zip(*v) for v in samples)]


def report(samples):
    for size in (3, 65536):
        print("body", size)
        passes = 0
        for base in ("stock", "shared", "kestrel"):
            pairs = [[samples[size, r, label] for label in (base, base + "2")] for r in range(1, 7)]
            keys = pairs[0][0].keys()
            print(base, {k: round(float(median(v[k] for group in pairs for v in group)), 2) for k in keys})
        for a, b in (("shared", "stock"), ("shared2", "stock2"), ("stock", "kestrel"),
                     ("stock2", "kestrel2"), ("stock2", "stock"), ("shared2", "shared"),
                     ("kestrel2", "kestrel")):
            rows = [(samples[size, i, a], samples[size, i, b]) for i in range(1, 7)]
            print(a, "/", b, {k: round(float(median(x[k] / y[k] for x, y in rows) - 1) * 100, 2)
                               for k in ("cpu", "rate", "tail")}, sum(x["cpu"] < y["cpu"] for x, y in rows))
        lower, faster = 0, 0
        for i in range(1, 7):
            stock, shared, terminal, stock2, shared2, terminal2 = [samples[size, i, label] for label in NAMES]
            passes += gates((shared["cpu"], shared2["cpu"]), (stock["cpu"], stock2["cpu"]))
            lower += max(stock["cpu"], stock2["cpu"]) < min(terminal["cpu"], terminal2["cpu"])
            faster += min(stock["rate"], stock2["rate"]) > max(terminal["rate"], terminal2["rate"])
        print("CPU crossings", passes, "of 6")
        print("both stock copies vs both Kestrel copies", lower, "lower CPU,", faster, "higher GET/s")


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    with (folder / "cost.csv").open() as file:
        print("helper ns, B", loops(csv.reader(file)))
    with (folder / "trials.jsonl").open() as file:
        report(replay(map(json.loads, file)))
