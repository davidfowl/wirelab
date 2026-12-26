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
    for arm in run.ARMS:
        settings = data[arm]["settings"]
        if settings.get("drain_ms") != (1000 if kind == "busy" else None):
            raise ValueError("unexpected post-measurement drain")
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
                    or any(type(n) is not int or n <= 0 for n in (begin, start, stop, finish, *cpu, *counts))
                    or max(cpu) > finish - begin or m["peak_rss_bytes"] < m["rss_bytes"]):
                raise ValueError(f"invalid launch order or counters for {arm} {name}")
            end = finish


def costs(group):
    # CPU totals per launch include the observer. Both peaks include startup.
    servers = [r["server"] for r in group]

    def middle(rows, field, unit):
        return round(median(r[field] for r in rows) / unit, 2)

    return dict(cpu_ms=(middle(group, "client_cpu_ns", MS), middle(servers, "cpu_ns", MS)),
                peak_mib=(middle(group, "client_peak_kib", 1024), middle(servers, "peak_rss_bytes", 2**20)),
                allocated_bytes=middle(servers, "allocated_bytes", 1))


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
            confirmed = [r for r in group if "pressure" in r and "inconclusive" not in r]
            print(driver, "split" if split else "whole", costs(group),
                  "accepted slots", [r["pressure"]["slot"] for r in confirmed],
                  "median start to accept ms",
                  median(r["start_to_accept_ms"] for r in confirmed) if confirmed else None)
    return any(map(retirement.incomplete, rows))


def timing(group):
    """All attempts, including an accepted client with no verified response."""
    from . import idle
    waiters = [w for r in group for w in r["waiters"]]

    def stage(field):
        times = [w[field] - w["start"] for w in waiters if w[field] is not None]
        return dict(count=len(times), at_least_1s=sum(t >= idle.TARGET for t in times),
                    median_ms=round(median(times) / MS, 3) if times else None)

    return dict(attempted=len(waiters), accepted=stage("accept"), verified=stage("received"))


def silent(data, single):
    from . import idle
    rows = data["launches"]
    for (_, count, _), row in zip(run.schedule("idle"), rows, strict=True):
        idle.validate(row, count, single)
    for count in (1, 16):
        group = [r for r in rows if r["count"] == count]
        print(count, "waiters, displaced", [r["displaced"] for r in group],
              "eligible", [r["eligible"] for r in group],
              "sent by first poll", [r["sent_by_poll"] for r in group],
              "polls", [r["polls"] for r in group], "slowest ms", [r["max_ms"] for r in group],
              timing(group), costs(group))
        for r in group:
            print(r["name"], "accepted (slot, ms from attempt)",
                  [(w["slot"], round((w["accept"] - w["start"]) / MS, 3))
                   for w in r["waiters"] if w["accept"] is not None])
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
