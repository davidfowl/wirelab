"""Reconcile the syscall builds with the 1,000-peer runs and replay four-sender trials."""
import argparse
import json
from math import isfinite
from pathlib import Path
import re
from statistics import median

from bench.csharp.idle_buffers.capacity.run import MEASURE, PEERS
from bench.scale.idle.report import require
from .. import report as sustained
from . import calls, probe


def records(path):
    with path.open() as stream:
        return list(map(json.loads, stream))


def small_groups(samples):
    result = {}
    binaries = {}
    for row, key in zip(samples, probe.schedule(), strict=True):
        number, size, name = key
        require((row["round"], row["size"], row["server"]) == key, "unexpected launch")
        require(int(row["requests"]) == MEASURE and int(row["new_connections"]) == 0
                and row["final_sweep"] == PEERS, "missing requests or changed sockets")
        binary = row["library"]
        require(re.fullmatch("[0-9a-f]{64}", binary) and binaries.setdefault(name, binary) == binary,
                "changed build")
        require(min(int(row[k]) for k in ("wall_ns", "cpu_ns", "pss_kib", "allocated", "rss_kib")) > 0
                and 0 <= row["gen2"] <= row["gen0"], "invalid measurement")
        require(0 < float(row["p50_us"]) <= float(row["p99_us"]) and isfinite(float(row["p99_us"])),
                "invalid latency")
        result[number, size, name] = row
    require(binaries["stock"] == binaries["repeat"] != binaries["direct"], "wrong controls")
    return result


def reconcile(waves, idle, counts):
    calls.check(counts)
    rows, quiet = sustained.read(waves, idle)
    # The unmodified sustained driver labels its candidate "lazy". Here that
    # executable is direct. In calls.jsonl "lazy" denotes the shipping reader.
    for record in counts:
        arm = "lazy" if record["server"] == "direct" else "stock"
        require(all(rows[1, arm, 1][k] == record[k] for k in ("library", "client", "app")),
                "traced and untraced builds disagree")
    return rows, quiet


def report(folder):
    counts = records(folder / "calls.jsonl")
    rows, quiet = reconcile(records(folder / "trials.jsonl"), records(folder / "idle.jsonl"), counts)
    small = small_groups(records(folder / "prompt.jsonl"))
    calls.report(counts)
    print("Sustained labels: stock and repeat are main, lazy is direct")
    sustained.report(rows, quiet)
    print("four senders: size, reader, CPU us/GET, B/GET, PSS MiB, p99 us, GET/s")
    for size in probe.SIZES:
        for name in ("stock", "direct", "repeat"):
            series = [row for (_, s, n), row in small.items() if name == n and size == s]
            values = [(r["cpu_ns"] / MEASURE / 1000, r["allocated"] / MEASURE, r["pss_kib"] / 1024,
                       float(r["p99_us"]), 1e9 * MEASURE / int(r["wall_ns"])) for r in series]
            print(size, name, *(round(median(col), 2) for col in zip(*values)))
        ratios = [small[i, size, "direct"]["cpu_ns"] * 2 /
                  (small[i, size, "stock"]["cpu_ns"] + small[i, size, "repeat"]["cpu_ns"]) for i in range(1, 4)]
        print("CPU ratios against paired mean", [round(x, 3) for x in ratios])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=probe.HERE)
    report(parser.parse_args().folder)
