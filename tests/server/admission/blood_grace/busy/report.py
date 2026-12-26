"""Validate #195 histories, then retain aggregate counters and loss intervals."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from tests.library.busy_timeline import MS, ordered
from ...blood_busy.report import clients
from ...blood_timing.replay import INPUT, events, owners, require, stamp
from .run import ARMS, SLOTS, label, schedule

HERE = Path(__file__).parent
EXPECTED = 8 * 41


def floor(row):
    return (300 if row["arm"] == "ranked" else 100) * MS


def natural(n):
    return type(n) is int and 0 <= n < 2**63


def validate_builds(header):
    expected = {label(a, log) for a in ARMS for log in (False, True)}
    builds = header["builds"]
    require(set(builds) == expected and len(set(builds.values())) == 4 and
            all(re.fullmatch("[0-9a-f]{64}", h) for h in builds.values()), "wrong builds")
    require([header[k] for k in ("slots", "rounds", "pause_ms")] == [8, 40, 30], "workload changed")
    require(len(header["cpus"]) == len(set(header["cpus"])) == 2 and
            all(map(natural, header["cpus"])), "wrong CPU pair")


def match(row, case, header):
    require(all(type(row[k]) is type(v) and row[k] == v for k, v in case.items()), "wrong order")
    require(row["binary"] == header["builds"][label(case["arm"], case["logged"])], "wrong executable")
    cpus = header["cpus"]
    require(row["client_cpu"] == cpus[:1] and row["server_cpu"] == cpus[int(case["apart"])],
            "wrong CPU placement")


def workers(t):
    peers = events(t["events"])
    w = t["waiter"]
    group = {c["port"] for c in t["clients"]}
    require(len(peers) == SLOTS + 2 and set(peers) == group | {w["port"], t["ready"]}, "wrong peers")
    ordered(stamp(peers[t["ready"]], "leave"), t["start_ns"])
    waiting = peers[w["port"]]
    [read] = [e.ns for e in waiting if e.name in INPUT]
    entered = stamp(waiting, "enter")
    # The server can read before sendall returns to the client.
    ordered(w["start"], stamp(waiting, "accept"), entered, read, w["received"])
    ordered(w["connected"], read)
    summary = dict(full=set(owners(peers, w["start"])) == group,
                   enter_ns=entered - w["start"], before_suffix=0, starts=0, retired=0)
    decisions = {}
    for i, peer in enumerate(t["clients"]):
        own = peers[peer["port"]]
        ordered(t["start_ns"], stamp(own, "accept"), stamp(own, "enter"))
        sends, done = peer["sends"], peer["replies"]
        inputs = [e for e in own if e.name in INPUT]
        require(len(done) <= len(inputs) <= len(sends), "wrong request start count")
        summary["starts"] += len(inputs)
        for n, e in enumerate(inputs):
            prefix = n > 0 and t["split"]
            ordered(sends[n - 1 if prefix else n], e.ns)
            if n < len(done):
                ordered(e.ns, done[n])
            if e.name == "buffered":
                require(prefix and own[own.index(e) - 1].name in INPUT, "unexpected buffered input")
            if e.ns < sends[n]:
                require(prefix and e.value == 1, "only G available before suffix")
                summary["before_suffix"] += 1
        seen = 0
        for j, e in enumerate(own):
            if e.name in INPUT:
                seen += 1
            if e.name == "selected":
                require(seen and e.ns - e.value >= floor(t), "incorrect selection age")
                require(set(owners(peers, e.ns)) == group, "selection without full occupancy")
                ordered(w["start"], e.ns, entered)
            if e.name == "retire":
                summary["retired"] += 1
                ordered(inputs[-1].ns, e.value, own[j-1].ns, e.ns, stamp(own, "leave"), entered)
                if seen < len(sends):
                    require("failure" in peer and seen == len(done), "retirement index mismatch")
                    decisions[i] = (e.value, own[j-1].ns, e.ns)
    summary["after_last"] = summary["retired"] - len(decisions)
    return summary, decisions


def project(t, case, header):
    match(t, case, header)
    require("aborted" not in t, "aborted run")
    counts, failures = clients(t)
    w = t["waiter"]
    require("received" in w, "waiter missing verified reply")
    row = dict(case, binary=t["binary"], client_cpu=t["client_cpu"], server_cpu=t["server_cpu"],
               replies=counts["replies"], unattempted=counts["unattempted"], losses=[],
               waiter_ns=w["received"] - w["start"], server_us=t["server_cpu_us"],
               peak_kib=t["peak_kib"], client_ns=t["client_cpu_ns"], elapsed_ns=t["end_ns"]-t["start_ns"],
               pause_max_ms=counts["pause_ms"]["100"], sleep_p99_ms=counts["sleep_overshoot_ms"]["99"],
               reply_p99_ms=counts["reply_ms"]["99"])
    decisions = {}
    if t["logged"]:
        row["worker"], decisions = workers(t)
    else:
        require(not t["events"], "unexpected log")
    for failure in failures:
        i = failure["index"]
        c = t["clients"][i]
        require(failure["error"] == "AssertionError(b'')", "unclassified failure")
        ns = [c["sends"][-2], c["replies"][-1], c["sends"][-1], w["start"], c["sent"][-1],
              failure["failed"], *decisions.get(i, ())]
        row["losses"].append(dict(client=i, number=failure["number"], ns=[x-t["start_ns"] for x in ns]))
    return row


def validate(row, case, header):
    match(row, case, header)
    for k in ("replies", "unattempted", "waiter_ns", "server_us", "peak_kib", "client_ns", "elapsed_ns"):
        require(natural(row[k]) and (k == "unattempted" or row[k] > 0), "invalid counter")
    require(row["waiter_ns"] <= row["elapsed_ns"], "invalid waiter duration")
    for k in ("pause_max_ms", "sleep_p99_ms", "reply_p99_ms"):
        require(type(row[k]) in (int, float) and 0 <= row[k] <= row["elapsed_ns"]/MS + .001,
                "invalid time")
    require(row["pause_max_ms"] >= 30 and row["elapsed_ns"] >= 200 * MS + row["waiter_ns"],
            "impossible busy run")
    misses = row["losses"]
    require(len({m["client"] for m in misses}) == len(misses), "duplicate failure")
    require(row["replies"] + len(misses) + row["unattempted"] == EXPECTED and
            sum(40 - m["number"] for m in misses) == row["unattempted"], "incorrect loss totals")
    linked = 0
    for m in misses:
        require(natural(m["client"]) and m["client"] < SLOTS and natural(m["number"]) and
                1 <= m["number"] <= 40, "invalid failure index")
        require(all(map(natural, m["ns"])), "invalid failure sample")
        prev, verified, attempt, waiter, sent, failed, *samples = m["ns"]
        ordered(prev, verified, attempt, sent, failed, row["elapsed_ns"])
        ordered(200 * MS, waiter, waiter + row["waiter_ns"], row["elapsed_ns"])
        if m["number"] > 1:
            # Before the previous attempt, follow-up 1 has its optional
            # hold and each further follow-up requires a 30 ms sleep.
            minimum = (row["hold_ms"] + (m["number"] - 2) * 30) * MS
            require(prev >= minimum, "missing earlier client sleeps")
            # The capture rounds maximum client pauses to a microsecond.
            upper = round(row["pause_max_ms"] * MS) + 500
            require(30 * MS <= attempt - verified <= upper, "impossible client pause")
        else:
            require(attempt - verified >= row["hold_ms"] * MS, "missing first hold")
        if samples:
            require(row["logged"], "unlogged retirement")
            mark, selected, retired = samples
            ordered(prev, mark, mark + floor(row), selected, retired, waiter + row["worker"]["enter_ns"])
            ordered(waiter, selected)
            linked += 1
    require(("worker" in row) == case["logged"], "wrong observation mode")
    if row["logged"]:
        w = row["worker"]
        require(type(w["full"]) is bool and all(natural(w[k]) for k in
                ("enter_ns", "before_suffix", "starts", "retired", "after_last")), "wrong worker counters")
        require(0 < w["enter_ns"] <= row["waiter_ns"], "entry after reply")
        require(row["replies"] <= w["starts"] <= row["replies"] + len(misses) - linked,
                "inconsistent request starts")
        require(linked + w["after_last"] == w["retired"] <= SLOTS, "inconsistent retirements")
        require(w["before_suffix"] <= (w["starts"] - SLOTS if row["split"] else 0), "bad split count")


def replay(path, export=None):
    rows = []
    with path.open() as src:
        header = json.loads(next(src))
        validate_builds(header)
        for case, raw in zip(schedule(), map(json.loads, src), strict=True):
            row = project(raw, case, header) if export else raw
            validate(row, case, header)
            rows.append(row)
    if export:
        with export.open("x") as dst:
            for item in [header, *rows]:
                print(json.dumps(item, separators=(",", ":"), allow_nan=False), file=dst)
        require(rows == replay(export), "projection failed round trip")
    return rows


def paired(regular):
    print("apart logged split pairs ranked_later median_waiter_delta_ms median_server_CPU_delta_ms")
    for apart in (True, False):
        for logged in (False, True):
            for split in (False, True):
                part = [r for r in regular if (r["apart"], r["logged"], r["split"]) == (apart, logged, split)]
                groups = {}
                for r in part:
                    groups.setdefault(r["repeat"], {})[r["arm"]] = r
                def deltas(key):
                    return [pair["ranked"][key] - pair["stock"][key] for pair in groups.values()]
                wait = deltas("waiter_ns")
                print(apart, logged, split, len(wait), sum(x > 0 for x in wait),
                      round(median(wait) / MS, 3), round(median(deltas("server_us")) / 1000, 3))


def report(rows):
    print("logged split arm replies EOF unattempted wait_ms sleep_p99_ms reply_p99_ms server_ms client_ms peak_MiB")
    regular = [r for r in rows if not r["hold_ms"]]
    for log in (False, True):
        for split in (False, True):
            for arm in ARMS:
                part = [r for r in regular if (r["logged"], r["split"], r["arm"]) == (log, split, arm)]
                print(log, split, arm, sum(r["replies"] for r in part), sum(len(r["losses"]) for r in part),
                      sum(r["unattempted"] for r in part),
                      *(round(median(r[k] for r in part) / unit, 3) for k, unit in
                        (("waiter_ns", MS), ("sleep_p99_ms", 1), ("reply_p99_ms", 1),
                         ("server_us", 1000), ("client_ns", MS), ("peak_kib", 1024))))
    paired(regular)
    for i, r in enumerate(rows, 1):
        if r["hold_ms"] or r["losses"]:
            print(i, r["arm"], "split" if r["split"] else "whole", "hold", r["hold_ms"],
                  "wait ms", round(r["waiter_ns"]/MS, 3), "EOF", len(r["losses"]),
                  "unattempted", r["unattempted"])
    incomplete = [i for i, r in enumerate(rows, 1) if r["logged"] and not r["worker"]["full"]]
    print("Logged launches without eight owners at waiter start", incomplete)
    return int(bool(incomplete) or any(r["losses"] for r in regular))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", nargs="?", type=Path, default=HERE / "results.jsonl")
    cli.add_argument("--export", type=Path, help="validate raw file and save compact observations")
    args = cli.parse_args()
    raise SystemExit(report(replay(args.path, args.export)))
