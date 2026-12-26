"""Replay all launches. Distinguish a valid measurement from a successful workload."""
import argparse
import csv
import gzip
import io
import json
from pathlib import Path
import re

from tests.library import busy_progress, idle_slots
from tests.library.busy_timeline import MS, ordered
from tests.server.admission.blood_timing.replay import INPUT, events, owners, require, stamp
from .run import SLOTS, schedule

HERE = Path(__file__).parent
ARCHIVE = HERE / "runs.jsonl.gz"


def clients(trace):
    summary, failures = busy_progress.summarize(trace, slots=SLOTS)
    start, end = trace["start_ns"], trace["end_ns"]
    waiter = trace["waiter"]
    require(("received" in waiter) != ("error" in waiter) and
            ("failed" in waiter) == ("error" in waiter), "contradictory waiter result")
    # busy() starts the waiter after all initial replies, submitting the
    # eight worker jobs and requesting another 200 ms of sleep.
    ready = max(row["replies"][0] for row in trace["clients"])
    ordered(start, ready + 200 * MS, waiter["start"], waiter.get("received", waiter.get("failed")), end)
    require(bool(failures or "error" in waiter) == ("exception" in trace), "wrong failure status")
    for row in trace["clients"]:
        last = row["failure"]["failed"] if "failure" in row else row["sleep"][-1][1]
        ordered(start, row["sends"][0], last, end)
        if row.get("failure", {}).get("error") == "AssertionError(b'')":
            require(len(row["sent"]) == len(row["sends"]) - 1, "EOF without send completion")
        if trace["hold_ms"]:
            pauses = row["peeks"]
            require(len(pauses) == len(row["sends"]) - 1 and all(t is None for t in pauses[1:]),
                    "wrong hold schedule")
            before, after = pauses[0]
            ordered(row["replies"][0], before, before + trace["hold_ms"] * MS, after, row["sends"][1])
        else:
            require("peeks" not in row, "unexpected hold")
    return summary, failures


def worker_counts(trace):
    """Only compare absolute samples on the same Linux monotonic clock."""
    if not trace["logged"]:
        require(not trace["events"], "ordinary build has worker events")
        return {}
    peers = events(trace["events"])
    waiter, ready = trace["waiter"], trace["ready"]
    group = {p["port"] for p in trace["clients"]}
    require(len(group | {ready, waiter["port"]}) == SLOTS + 2 and
            set(peers) == group | {ready, waiter["port"]}, "worker and client identities differ")
    for own in peers.values():
        for prev, e in zip(own, own[1:]):
            if e.name == "buffered":
                require(prev.name in INPUT, "buffered without prior input")
            if e.name in {"selected", "retire"}:
                require(e.ns - e.value >= idle_slots.IDLE_MS * MS, "early idle decision")
    counts = dict(starts=0, before_suffix=0, retired=0, retired_before_attempt=0)
    for row in trace["clients"]:
        port = row["port"]
        own = peers[port]
        ordered(trace["start_ns"], stamp(own, "accept"), stamp(own, "enter"))
        starts = [e.ns for e in own if e.name in INPUT]
        done = row["replies"]
        attempts = row["sends"]
        require(len(done) <= len(starts) <= len(attempts), "wrong worker request count")
        counts["starts"] += len(starts)
        for n, ns in enumerate(starts):
            # A split GET may start in a previous read. Its completion still
            # requires this request's suffix. Neither write proves receipt.
            # prefix[k] marks the write carrying the G of request k + 1.
            lower = row["prefix"][n - 1] if trace["split"] and n else attempts[n]
            ordered(lower, ns)
            if n < len(done):
                ordered(ns, done[n])
            if trace["split"] and n and ns < attempts[n]:
                counts["before_suffix"] += 1
        selected = [e for e in own if e.name == "retire"]
        if selected:
            [retired] = selected
            counts["retired"] += 1
            ordered(starts[-1], retired.value, retired.ns, stamp(own, "leave"))
            if len(starts) < len(attempts) and retired.ns < attempts[len(starts)]:
                counts["retired_before_attempt"] += 1
            # Check the corroborating observations in this workload only.
            # A log does not prove what the kernel queue contained at poll.
            selection = own[own.index(retired) - 1]
            ordered(waiter["start"], selection.ns, retired.ns, stamp(peers[waiter["port"]], "enter"))
            require(set(owners(peers, selection.ns)) == group, "selection without eight incumbents")
    waiting = peers[waiter["port"]]
    admitted = stamp(waiting, "enter")
    ordered(waiter["start"], stamp(waiting, "accept"), admitted)
    if "received" in waiter:
        [read] = [e.ns for e in waiting if e.name in INPUT]
        ordered(waiter["sent"], read, waiter["received"])
        counts["waiter_enter_ms"] = round((admitted - waiter["start"]) / MS, 3)
        counts["enter_to_reply_ms"] = round((waiter["received"] - admitted) / MS, 3)
    return counts


def summarize(trace, case, cpus):
    require("aborted" not in trace and all(type(trace[k]) is type(v) and trace[k] == v
                                          for k, v in case.items()), "wrong launch order")
    require(trace["client_cpu"] == cpus[:1] and trace["server_cpu"] == cpus[int(case["apart"])],
            "wrong placement")
    require(all(type(trace[k]) is int and trace[k] > 0
                for k in ("peak_kib", "server_cpu_us", "client_cpu_ns")), "bad process counter")
    summary, failures = clients(trace)
    result = dict(case, replies=summary["replies"], failed=len(failures),
                  unattempted=summary["unattempted"], waiter_ms=summary["waiter_ms"],
                  waiter_error=summary["waiter_error"], server_us=trace["server_cpu_us"],
                  peak_kib=trace["peak_kib"], client_ms=round(trace["client_cpu_ns"] / MS, 3),
                  sleep_late_p99_ms=summary["sleep_overshoot_ms"]["99"],
                  pause_max_ms=summary["pause_ms"]["100"], reply_p99_ms=summary["reply_ms"]["99"])
    result.update(worker_counts(trace))
    return result


def launches(path, cases=schedule):
    with gzip.open(path, "rt") as source:
        header = json.loads(next(source))
        cpus = header["cpus"]
        require(len(set(cpus)) == len(cpus) == 2 and
                (header["slots"], header["rounds"], header["pause_ms"]) ==
                (SLOTS, idle_slots.BUSY_ROUNDS, idle_slots.BUSY_PAUSE_MS), "wrong workload")
        hashes = header["builds"]
        require(set(hashes) == {"ordinary", "logged"} and len(set(hashes.values())) == 2 and
                all(re.fullmatch("[a-f0-9]{64}", h) for h in hashes.values()) and
                re.fullmatch("[a-f0-9]{40}", header["revision"]), "wrong build metadata")
        for line, case in zip(source, cases(), strict=True):
            trace = json.loads(line)
            yield trace, summarize(trace, case, cpus)


def replay(path):
    return [row for _, row in launches(path)]


def render(rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=dict.fromkeys(k for r in rows for k in r),
                            lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?", default=ARCHIVE)
    parser.add_argument("--require-progress", action="store_true")
    args = parser.parse_args()
    rows = replay(args.archive)
    table = render(rows)
    print(table, end="")
    if args.archive == ARCHIVE:
        require(table == (HERE / "summary.csv").read_text(), "stale summary")
    if args.require_progress and any((r["failed"] or r["waiter_error"]) and not r["hold_ms"] for r in rows):
        raise SystemExit("Busy workload lost requests")
