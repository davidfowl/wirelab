"""Recheck matched builds and retain every failed or unclassified launch."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median

from tests.server.admission.driver_retirement import report as retirement
from . import run

MS = 1_000_000


def check_builds(data):
    if set(data) != set(run.ARMS):
        raise ValueError("expected both policies")
    a, b = (data[arm]["settings"] for arm in run.ARMS)
    if (a["client"] == a["other"] or set(a["builds"]) != retirement.FILES
            or any(type(a[k]) is not int or a[k] < 0 for k in ("client", "other"))):
        raise ValueError("unexpected CPU assignment or files")
    lib = b["builds"]["Http11.dll"]
    if (lib == a["builds"]["Http11.dll"]
            or b != dict(a, builds={**a["builds"], "Http11.dll": lib})
            or any(not re.fullmatch("[0-9a-f]{64}", h) for h in [lib, *a["builds"].values()])):
        raise ValueError("only Http11.dll may differ")


def check_order(kind, data):
    end = 0
    rows = (data[arm]["launches"] for arm in run.ARMS)
    for (name, _, _), stock, single in zip(run.schedule(kind), *rows, strict=True):
        pair = dict(stock=stock, single=single)
        for arm in run.arms(name):
            row = pair[arm]
            m = row["server"]
            begin, start, stop, finish = (m[k] for k in
                                          ("workers_start_ns", "start_ns", "end_ns", "workers_end_ns"))
            cpu = m["cpu_ns"], row["client_cpu_ns"]
            counts = row["client_peak_kib"], m["rss_bytes"], m["peak_rss_bytes"], m["allocated_bytes"]
            if (row["name"] != name or not end < begin <= start < stop <= finish
                    or any(type(n) is not int or n <= 0 for n in (*cpu, *counts))
                    or max(cpu) > finish - begin or m["peak_rss_bytes"] < m["rss_bytes"]):
                raise ValueError(f"invalid launch order or counters for {arm} {name}")
            end = finish


def costs(group):
    # CPU totals per launch include the observer. Both peaks include startup.
    def pair(key, unit):
        return tuple(round(median(get(r) for r in group) / unit, 2) for get in key)

    return dict(cpu_ms=pair((lambda r: r["client_cpu_ns"], lambda r: r["server"]["cpu_ns"]), MS),
                peak_mib=pair((lambda r: r["client_peak_kib"] * 1024,
                               lambda r: r["server"]["peak_rss_bytes"]), 2**20),
                allocated_bytes=median(r["server"]["allocated_bytes"] for r in group))


def check_busy(data, single):
    records = retirement.validate(data)
    # A successful claim is not necessarily a lost client. Only compare
    # matched retirements here. Unmatched ones keep the verdict incomplete.
    for r in data["launches"]:
        claims = r["survivors"] + [m["worker"] for m in r["misses"] if "worker" in m]
        by_poll = Counter(t["poll"] for t in claims)
        if max(by_poll.values(), default=0) > (1 if single else retirement.SLOTS // 8):
            raise ValueError("observed claims exceed the poll budget")
    return records


def busy(data, single):
    workers = check_busy(data, single)
    rows = data["launches"]
    triples = [t for r in rows if (t := retirement.order.counterexample(r))]
    print("Lean intervals", retirement.order.prove(workers, triples),
          "no-cut examples", len(triples))
    if workers:
        print("Lean pre-attempt bounds", retirement.prove_overlap(workers))
    retirement.summarize(rows)
    for driver in ("threads", "loop"):
        for split in (False, True):
            group = [r for r in rows if r["split"] == split and r["name"].endswith(driver)]
            print(driver, "split" if split else "whole", costs(group))
    return any(map(retirement.incomplete, rows))


def silent(data, single):
    from . import idle
    rows = data["launches"]
    for (_, count, _), row in zip(run.schedule("idle"), rows, strict=True):
        idle.validate(row, count, single)
    for count in (1, 16):
        group = [r for r in rows if r["count"] == count]
        print(count, "waiters, displaced", [r["displaced"] for r in group],
              "polls", [r["polls"] for r in group], "slowest ms", [r["max_ms"] for r in group],
              "late", sum(r["late"] for r in group), costs(group))
    return any(map(idle.failed, rows))


def replay(kind, data):
    check_builds(data)
    check_order(kind, data)
    failed = False
    for arm in run.ARMS:
        print(arm, "client and server costs in that order")
        failed |= (busy if kind == "busy" else silent)(data[arm], arm == "single")
    if failed:
        raise SystemExit("Loss or incomplete observation retained")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind", choices=("busy", "idle"))
    cli.add_argument("path", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    data = (run.extract(args.path, args.kind) if args.path.is_dir()
            else json.loads(args.path.read_text()))
    replay(args.kind, data)
