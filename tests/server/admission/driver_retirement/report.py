"""Summarize both drivers without treating every retirement as a lost reply."""
import argparse
import json
import math
from pathlib import Path
import re
from statistics import median

from tests.library import busy_progress as progress, busy_timeline as timeline
from tests.server.admission.busy_gap.report import prove as prove_overlap, split_wait, trial
from tests.server.admission.drivers import run as drivers
from . import order, survivors
from .run import schedule

SLOTS, ROUNDS, MS = progress.SLOTS, progress.ROUNDS, progress.MS
FILES = {"Example.dll", "Http11.dll", "Meter.dll", "idle_slots.py", "event_loop.py"}


def extract(root):
    info = json.loads((root / "builds.json").read_text())
    results = []
    for name, case, driver in schedule():
        folder = root / name
        trace = json.loads((folder / "clients.json").read_text())
        progress.check_window(trace)
        row = trial(folder, info, "apart", case)
        if trace["client_cpu_ns"] != row["client_cpu_ns"]:
            raise ValueError("client CPU mismatch")
        events = list(timeline.events(folder / "server.log"))
        peers = {p["port"] for p in trace["clients"]}
        row.update(name=name, driver=trace["driver"], split=trace["split"], server=trace["metrics"],
                   client_cpus=trace["client_cpus"], server_cpus=trace["server_cpus"],
                   throttles=trace["throttles"], survivors=survivors.collect(trace, events),
                   retirements=sum(e.name == "retire" and e.port in peers for e in events),
                   **drivers.timing(trace))
        if not row["waiter_error"]:
            row["overlap"] = drivers.long_pauses(trace["clients"], trace["waiter"])
        # Keep exception text and any unrecognized diagnostics in the local capture.
        row["exception"] = "exception" in row
        if "inconclusive" in row:
            row["inconclusive"] = ("missing close" if row["inconclusive"] ==
                                   "ValueError('expected one close, got 0')" else "incomplete observation")
        if row["waiter_error"] is not None:
            row["waiter_error"] = "failed"
        for miss in row["misses"]:
            miss["error"] = "EOF" if miss["error"] == "AssertionError(b'')" else "other"
            miss.pop("reason", None)
        results.append(row)
    return dict(settings=info, launches=results)


def loss(miss):
    t = miss["worker"]
    if ("verified" in t or type(t["slot"]) is not int or not 0 <= t["slot"] < SLOTS
            or type(t["port"]) is not int or not 0 < t["port"] <= 65535
            or miss["error"] != "EOF" or t["decision"] != "retire" or t["mode"] != "busy"
            or (t["index"], t["number"], t["eof"]) != (miss["index"], miss["number"], miss["failed"])
            or t["mark"] // MS != t["stamp"] or t["observed"] != t["stamp"]
            or not t["poll"] // MS <= t["scan"] <= t["candidate"] // MS
            or t["scan"] - t["stamp"] < progress.idle_slots.IDLE_MS
            or miss["since_send_ns"] != t["follow"] - t["send"]
            or miss["observation"] != progress.order(t)
            or any(miss[k] != v for k, v in split_wait(t).items())):
        raise ValueError("unmatched EOF")
    timeline.ordered(*(t[k] for k in ("send", "read", "resume", "respond", "replied", "mark",
                                      "poll", "candidate", "decision_ns", "read_cancel",
                                      "shutdown", "close", "release")))
    timeline.ordered(t["respond"], t["received"], t["follow"], t["sent"], t["eof"])
    return t


def check_waiter(row):
    meter = row["server"]
    duration = meter["end_ns"] - meter["start_ns"]
    if (not 200 * MS <= row["waiter_offset_ns"] <= duration
            or not 0 <= row["launch_spread_ns"] <= duration):
        raise ValueError("client timing outside launch")
    if row["waiter_error"] is not None:
        if row["waiter_error"] != "failed" or row["waiter_ms"] is not None:
            raise ValueError("inconsistent waiter failure")
        return

    # Each incumbent attempts the initial GET and an unslept follow-up.
    pauses = row["replies"] + row["failed"] - 2 * SLOTS
    overlap = row["overlap"]
    if (not 0 < row["waiter_ms"] <= round((duration - row["waiter_offset_ns"]) / MS, 3)
            or set(overlap) != {"before", "partial", "after", "at_least_100ms"}
            or any(type(n) is not int or n < 0 for n in overlap.values())
            or not sum(overlap.values()) == row["pauses_at_least_100ms"] <= pauses):
        raise ValueError("inconsistent waiter or pause count")
    if "inconclusive" in row:
        return

    # Queue delays retain nanosecond precision. Only waiter_ms is rounded.
    p = row["pressure"]
    start = p["accept_ns"] - round(row["start_to_accept_ms"] * MS)
    end = p["accept_ns"] + round(row["accept_to_reply_ms"] * MS)
    if (p["slots"] != SLOTS or type(p["slot"]) is not int or not 0 <= p["slot"] < SLOTS
            or p["accept_ns"] <= p["poll_ns"]
            or (p["accept_ns"] - p["poll_ns"]) / MS != row["poll_to_accept_ms"]
            or round((end - start) / MS, 3) != row["waiter_ms"]):
        raise ValueError("inconsistent pressure")
    timeline.ordered(meter["start_ns"] + row["waiter_offset_ns"], start, p["poll_ns"],
                     p["accept_ns"], end, meter["end_ns"])


def check_workers(row, workers):
    # Raw replay requires one decision per selected socket. Under confirmed
    # pressure all incumbents also owned distinct slots at the first poll.
    keys = ("port", "index", "slot") if "pressure" in row else ("port", "index")
    if (len(workers) > row["retirements"]
            or any(len({t[k] for t in workers}) != len(workers) for k in keys)):
        raise ValueError("retirement counted twice")
    start, end = row["server"]["start_ns"], row["server"]["end_ns"]
    for t in workers:
        timeline.ordered(start, t["replied"], t["mark"], t["poll"], t["decision_ns"], end)
        if "previous_send" in t:
            timeline.ordered(start, t["previous_send"])
        if "eof" in t:
            timeline.ordered(start, t["send"])
        timeline.ordered(start, t["received"], t["follow"],
                         t["eof"] if "eof" in t else t["verified"], end)
        if "pressure" in row:
            p = row["pressure"]
            timeline.ordered(p["poll_ns"], t["poll"], p["accept_ns"])
            if "eof" in t and t["waiter_accept"] != p["accept_ns"]:
                raise ValueError("different waiter acceptance")
            if t["slot"] == p["slot"]:
                # A survivor must dispatch before releasing this slot. Client
                # verification can lag acceptance. Only EOFs retain release.
                last_owner_event = t["release"] if "eof" in t else t["respond"]
                timeline.ordered(last_owner_event, p["accept_ns"])


def check(row, info, name, case, driver):
    expected = drivers.idle_slots if driver == "threads" else drivers.event_loop
    if (row["name"] != name or row["split"] is not (case == "pipelined")
            or row["driver"] != expected.__name__ or row["client_cpus"] != [info["client"]]
            or row["server_cpus"] != [info["other"]]):
        raise ValueError("wrong driver, schedule or affinity")
    misses = row["misses"]
    if (row["failed"] != len(misses) or len({m["index"] for m in misses}) != len(misses)
            or any(not 0 <= m["index"] < SLOTS or not 1 <= m["number"] <= ROUNDS for m in misses)
            or row["unattempted"] != sum(ROUNDS - m["number"] for m in misses)
            or row["replies"] + len(misses) + row["unattempted"] != SLOTS * (ROUNDS + 1)
            or not 0 <= row["started_by_waiter"] <= SLOTS
            or not row["started_by_waiter"] <= row["attempts_by_waiter"] <= SLOTS * ROUNDS - row["unattempted"]):
        raise ValueError("inconsistent workload")
    check_waiter(row)
    for miss in misses:
        if "worker" not in miss and miss.get("observation", "unknown") != "unknown":
            raise ValueError("unmatched failure has an attributed cause")
    workers = [loss(m) for m in misses if "worker" in m]
    for t in row["survivors"]:
        survivors.check(t, row["split"])
        if "eof" in t or any(m["index"] == t["index"] and m["number"] <= t["number"] for m in misses):
            raise ValueError("unverified survivor")
        workers.append(t)
    check_workers(row, workers)
    return workers


def validate(data):
    info = data["settings"]
    if (info["client"] == info["other"] or set(info["builds"]) != FILES
            or any(type(info[k]) is not int or info[k] < 0 for k in ("client", "other"))
            or info.get("drain_ms", 0) not in (0, 1000)
            or any(not re.fullmatch("[0-9a-f]{64}", h) for h in info["builds"].values())):
        raise ValueError("invalid settings")
    workers = []
    end = 0
    for row, args in zip(data["launches"], schedule(), strict=True):
        meter = row["server"]
        for field in ("pause_ms", "reply_ms", "sleep_overshoot_ms"):
            if row[field] is None and row["replies"] == SLOTS:
                continue
            values = [row[field][q] for q in ("50", "99", "100")]
            if (any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in values)
                    or values != sorted(values)):
                raise ValueError("invalid percentiles")
        outer, start, finish, last = (meter[k] for k in
                                      ("workers_start_ns", "start_ns", "end_ns", "workers_end_ns"))
        counters = (meter["cpu_ns"], row["client_cpu_ns"], meter["allocated_bytes"],
                    meter["rss_bytes"], meter["peak_rss_bytes"])
        if (any(type(v) is not int or v <= 0 for v in (outer, start, finish, last, *counters))
                or not end < outer <= start < finish <= last
                or max(meter["cpu_ns"], row["client_cpu_ns"]) > last - outer
                or meter["peak_rss_bytes"] < meter["rss_bytes"]):
            raise ValueError("invalid counters or overlapping launches")
        end = last
        workers.extend(check(row, info, *args))
    return workers


def summarize(rows):
    for split in (False, True):
        for driver in ("threads", "loop"):
            group = [r for r in rows if r["split"] == split and r["name"].endswith("-" + driver)]
            totals = {key: sum(r[key] for r in group) for key in
                      ("replies", "failed", "unattempted", "retirements", "pauses_at_least_100ms")}
            totals["attempted"] = totals["replies"] + totals["failed"]
            totals["pressure_confirmed"] = sum("pressure" in r and "inconclusive" not in r for r in group)
            print("split" if split else "whole", driver, totals)
            times = [r["waiter_ms"] for r in group if r["waiter_error"] is None]
            print("verified waiters, median ms", len(times), median(times) if times else None)
            print("median client CPU ms, server CPU ms, allocated B, peak RSS MiB, replies/s, p99 pause and reply ms",
                  round(median(r["client_cpu_ns"] for r in group) / MS, 2),
                  round(median(r["server"]["cpu_ns"] for r in group) / MS, 2),
                  median(r["server"]["allocated_bytes"] for r in group),
                  round(median(r["server"]["peak_rss_bytes"] for r in group) / 2**20, 2),
                  round(median(r["replies"] * 1e9 / (r["server"]["end_ns"] - r["server"]["start_ns"])
                               for r in group)),
                  *(median(r[k]["99"] for r in group if r[k]) if any(r[k] for r in group) else None
                    for k in ("pause_ms", "reply_ms")))
            for r in group:
                unmatched = r["retirements"] - len(r["survivors"]) - sum("worker" in m for m in r["misses"])
                if unmatched:
                    print(r["name"], "unmatched retirements", unmatched)
                if "inconclusive" in r or r["waiter_error"]:
                    print(r["name"], r.get("inconclusive", r["waiter_error"]))
                for t in r["survivors"]:
                    print(r["name"], "verified after selection", t["index"], t["number"], order.classify(t),
                          "recheck", t["recheck"])
                for m in r["misses"]:
                    print(r["name"], "loss", m["index"], m["number"],
                          order.classify(m["worker"]) if "worker" in m else "unknown")
                    if "worker" in m and "pressure" in r:
                        t, p = m["worker"], r["pressure"]
                        print("retired and accepted slots", t["slot"], p["slot"],
                              "accept minus release ns", p["accept_ns"] - t["release"])


def incomplete(row):
    matched = len(row["survivors"]) + sum("worker" in m for m in row["misses"])
    return (row["failed"] or row["exception"] or row["waiter_error"] or "inconclusive" in row
            or row["started_by_waiter"] != SLOTS or matched != row["retirements"])


def replay(path, export=None):
    data = extract(path) if path.is_dir() else json.loads(path.read_text())
    workers = validate(data)
    triples = {r["name"]: triple for r in data["launches"] if (triple := order.counterexample(r))}
    print("Lean checked", order.prove(workers, triples.values()), "retirement intervals")
    for name, triple in triples.items():
        print(name, "no single pause cutoff, verified / EOF / verified (client, ns)",
              [(t["index"], t["follow"] - t["received"]) for t in triple])
    if workers:
        print("Lean checked", prove_overlap(workers), "pre-attempt overlap bounds")
    summarize(data["launches"])
    if export:
        with export.open("x") as file:
            print(json.dumps(data, indent=2), file=file)
    if any(map(incomplete, data["launches"])):
        raise SystemExit("Loss or incomplete observation retained")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    cli.add_argument("--export", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    replay(args.path, args.export)
