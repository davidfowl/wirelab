"""Run equal numbers of checked GETs on the two ordinary Blood builds."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic_ns, process_time_ns

from bench.library import memory, process_clock
from ....check import violation
from ....clock.replay import require
from ....run import drive, listener, percentile

CLIENTS, COUNT, LIMIT = 16, 320, 60
ORDER = ((1, "current"), (1, "gap"), (2, "gap"), (2, "current"))


def verdict(row):
    if len(row["done"]) != CLIENTS or min(row["done"]) != COUNT or max(row["done"]) != COUNT:
        return "incomplete client"
    if row["elapsed_ns"] >= LIMIT * 10**9:
        return "over time"
    return violation("crowded", row)


def run(binary, seed):
    with listener(str(binary)) as (server, port):
        pid = server.pid
        clock = process_clock(pid)
        before = memory(pid, "smaps_rollup", "Rss")
        start, cpu, host = monotonic_ns(), clock(), process_time_ns()
        tally = asyncio.run(drive(port, CLIENTS, LIMIT, .05, seed, 1, limit=COUNT))
        row = dict(server_ns=clock() - cpu, client_ns=process_time_ns() - host,
                   elapsed_ns=monotonic_ns() - start, before_kib=before,
                   after_kib=memory(pid, "smaps_rollup", "Rss"), peak_kib=memory(pid, "status", "VmHWM"))
    for k in ("lost", "lost_new", "noticed", "announced", "last_announced", "cut", "reconnects", "done"):
        row[k] = tally[k]
    row["shortest_ms"] = min(tally["served"], default=None)
    for k in ("admission", "reply"):
        row[k] = dict(count=len(tally[k]), p99_ms=percentile(tally[k], .99), max_ms=percentile(tally[k], 1))
    return dict(row, error=verdict(row))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    require(__debug__, "enable assertions")
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    failed = False
    for seed, policy in ORDER:
        binary = args.work.resolve() / policy / "plain/examples/blood/probe"
        result = run(binary, seed)
        result.update(cpu=cpu, sha256=sha256(binary.read_bytes()).hexdigest(), seed=seed, policy=policy)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= result["error"] is not None
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
