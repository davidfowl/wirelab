"""Check final TCP byte IDs, worker input and the final empty receive separately."""
import argparse
import gzip
import json
import math
from pathlib import Path
import re
from statistics import median

from tests.library import busy_progress as progress
from tests.library.busy_timeline import MS, ordered
from ..blood_busy import report as busy
from ..blood_timing.replay import INPUT, events, require
from ..receive_stamps.stamps import offsets
from ..transmit_time import report as tx
from . import order, worker, run


def packets(peer, records, split, offset, end):
    """Missing reports leave holes. Never shift another write onto that ordinal."""
    starts = peer["sends"]
    expected = {37 * (i + 1) - 1 + int(split and i < 40): i for i in range(len(starts))}
    windows = {}
    for record in records:
        ident, _ = record
        require(ident in expected, "unknown or duplicate final byte")
        n = expected.pop(ident)
        required = n + int(split and n < 40)
        limit = peer["replies"][required] if required < len(peer["replies"]) else end
        lo, hi = tx.interval(record, offset, split, n, starts[n], limit)
        windows[n] = dict(record=record, lo=lo, hi=hi, end=limit)
    return windows


def analyze(trace, row):
    before, after = trace["before"], trace["after"]
    offset = offsets(before, after)
    ordered(trace["start_ns"], before[0], before[2], after[0], after[2], trace["end_ns"])
    peers, waiter, stamps = trace["clients"], trace["waiter"], trace["tx"]
    require(len(stamps) == len(peers) + 1 and
            set(stamps) == {str(p["port"]) for p in [*peers, waiter]}, "TX identity mismatch")
    waiting = stamps[str(waiter["port"])]
    require(len(waiting) <= 1, "extra waiter timestamp")
    if waiting:
        tx.interval(waiting[0], offset, False, 0, waiter["connected"], waiter.get("received", after[0]))
    logged = events(trace["events"]) if trace["logged"] else {}
    if "send_hold_ms" in trace:
        require(set(trace["pauses"]) == {str(p["port"]) for p in peers}, "missing control pause")
    misses, widths, send, delays = [], [], [], []
    early = overlap = missing = post = 0
    for index, peer in enumerate(peers):
        port = peer["port"]
        windows = packets(peer, stamps[str(port)], trace["split"], offset, after[0])
        if "send_hold_ms" in trace:
            start, finish = trace["pauses"][str(port)]
            ordered(peer["sends"][1], start, start + trace["send_hold_ms"] * MS, finish, peer["sent"][0])
            if 1 in windows:
                require(finish <= windows[1]["hi"], "TX before hold ended")
        widths.extend(w["hi"] - w["lo"] for w in windows.values())
        for n, window in windows.items():
            if n:
                send.append(window["lo"] - peer["sends"][n])
                if n <= len(peer["sent"]):
                    post += peer["sent"][n - 1] < window["lo"]
        if logged:
            reads = [e.ns for e in logged[port] if e.name in INPUT]
            for n, read in enumerate(reads[1:], 1):
                # A split follow-up begins with the G in the preceding write.
                w = windows.get(n - int(trace["split"]))
                if w is None:
                    missing += 1
                elif w["hi"] < read:
                    delays.append(read - w["hi"])
                elif read < w["lo"]:
                    early += 1
                else:
                    overlap += 1
        if "failure" in peer:
            f = peer["failure"]
            n = f["number"]
            delay = (trace["pauses"][str(port)] if "send_hold_ms" in trace else
                     peer["peeks"][0] if trace["hold_ms"] else None)
            misses.append(dict(index=index, number=n, delay=delay, previous=peer["sends"][n - 1], verified=peer["replies"][n - 1],
                               attempt=peer["sends"][n], failed=f["failed"],
                               eof=f["error"] == "AssertionError(b'')",
                               post=peer["sent"][n - 1] if n <= len(peer["sent"]) else None,
                               window=windows.get(n), worker=worker.match(trace, index, n)))
    row.update(before=before, after=after, losses=misses, waiter_tx=bool(waiting),
               tx_count=len(widths), widest_ns=max(widths, default=0), after_post=post,
               attempt_to_tx_ms=progress.distribution(send), tx_to_input_ms=progress.distribution(delays),
               earlier_tx=len(delays), earlier_input=early, overlap=overlap, missing_input_tx=missing,
               duration_ns=trace["end_ns"] - trace["start_ns"], server_cpu=trace["server_cpu"],
               client_cpu=trace["client_cpu"][0])
    if row["waiter_error"] is not None:
        row["waiter_error"] = "failed"
    return row


def extract(path, controls=False):
    with gzip.open(path, "rt") as source:
        header = json.loads(next(source))
    cases = run.controls if controls else busy.schedule
    return dict(controls=controls, settings={k: header[k] for k in ("revision", "builds", "cpus", "python", "slots", "rounds", "pause_ms")},
                runs=[analyze(t, r) for t, r in busy.launches(path, cases)])


def check_loss(row, loss):
    n = loss["number"]
    attempt = loss["attempt"]
    ordered(row["before"][2], loss["previous"], loss["verified"], attempt, loss["failed"], row["after"][0])
    if row["repeat"]:
        require(loss["delay"] is None, "unexpected hold")
    else:
        start, finish = loss["delay"]
        require(n == 1, "wrong control follow-up")
        if "send_hold_ms" in row:
            ordered(attempt, start, start + row["send_hold_ms"] * MS, finish, loss["post"])
            if loss["window"]:
                require(finish <= loss["window"]["hi"], "early TX in control")
        else:
            ordered(loss["verified"], start, start + row["hold_ms"] * MS, finish, attempt)
    require(type(loss["eof"]) is bool and (not loss["eof"] or loss["post"] is not None),
            "EOF without a completed send")
    if loss["post"] is not None:
        ordered(attempt, loss["post"], loss["failed"])
    if loss["window"]:
        w = loss["window"]
        require(w["end"] == row["after"][0], "wrong failed write limit")
        require(tx.interval(w["record"], offsets(row["before"], row["after"]),
                            row["split"], n, attempt, w["end"]) == (w["lo"], w["hi"]), "wrong TX bounds")
    if loss["worker"]:
        t = loss["worker"]
        require(row["logged"] and not row["split"], "wrong worker attribution")
        ordered(loss["previous"], t["idle"], t["idle"] + 100 * MS, t["selected"], t["retired"], t["leave"])
        if loss["eof"]:
            # Retirement precedes the close that makes the client's read return EOF.
            ordered(t["retired"], loss["failed"])
        if loss["window"]:
            return attempt, w["lo"], w["hi"], t["selected"], t["retired"]
    return None


def validate(data):
    settings = data["settings"]
    builds = settings["builds"]
    require(set(builds) == {"ordinary", "logged"} and len(set(builds.values())) == 2 and
            all(re.fullmatch("[0-9a-f]{64}", h) for h in builds.values()) and
            re.fullmatch("[0-9a-f]{40}", settings["revision"]), "invalid build metadata")
    cpus = settings["cpus"]
    require(len(cpus) == len(set(cpus)) == 2 and all(type(c) is int and c >= 0 for c in cpus)
            and (settings["slots"], settings["rounds"], settings["pause_ms"]) == (8, 40, 30),
            "wrong placement or workload")
    cases = run.controls if data["controls"] else busy.schedule
    previous = 0
    samples, stamps = [], []
    for case, r in zip(cases(), data["runs"], strict=True):
        require(all(type(r[k]) is type(v) and r[k] == v for k, v in case.items())
                and ("send_hold_ms" in r) == data["controls"]
                and r["server_cpu"] == cpus[int(case["apart"])] and r["client_cpu"] == cpus[0],
                "wrong schedule")
        low, high = offsets(r["before"], r["after"])
        require(previous < r["before"][0] and r["after"][2] - r["before"][0] <= r["duration_ns"]
                and 0 <= r["widest_ns"] <= high - low, "bad clock or launch order")
        previous = r["after"][2]
        losses = r["losses"]
        attempted = r["replies"] + r["failed"]
        require(len(losses) == r["failed"] == len({m["index"] for m in losses}) and
                all(0 <= m["index"] < 8 and 1 <= m["number"] <= 40 for m in losses)
                and r["unattempted"] == sum(40 - m["number"] for m in losses)
                and attempted + r["unattempted"] == 328, "inconsistent request accounting")
        require(0 <= r["after_post"] <= min(r["tx_count"], attempted - 8) and r["tx_count"] <= attempted and
                r["missing_input_tx"] <= attempted - r["tx_count"] and
                sum(m["window"] is None for m in losses) <= attempted - r["tx_count"],
                "inconsistent TX accounting")
        counts = [r[k] for k in ("earlier_tx", "earlier_input", "overlap", "missing_input_tx")]
        require(all(type(v) is int and v >= 0 for v in counts)
                and sum(counts) == (r["starts"] - 8 if r["logged"] else 0), "wrong input count")
        if r["logged"]:
            matched = [m for m in losses if m["worker"] is not None]
            early = sum(m["worker"]["retired"] < m["attempt"] for m in matched)
            # Each matched terminal empty receive precludes an input marker
            # for that GET. Unmatched workers remain unknown.
            require(r["replies"] <= r["starts"] <= attempted - len(matched) and
                    len(matched) <= r["retired"] <= 8 and
                    early <= r["retired_before_attempt"] <= early + r["retired"] - len(matched) and
                    0 <= r["before_suffix"] <= (r["starts"] - 8 if r["split"] else 0), "wrong worker counts")
        require(all(type(r[k]) is int and r[k] > 0 for k in ("server_us", "peak_kib", "duration_ns"))
                and math.isfinite(r["client_ms"]) and r["client_ms"] > 0 and
                (r["waiter_error"] is None) == (r["waiter_ms"] is not None), "bad metrics")
        duration = round(r["duration_ns"] / MS, 3)
        for k in ("sleep_late_p99_ms", "pause_max_ms", "reply_p99_ms"):
            require(0 <= r[k] <= duration, "timing outside workload")
        if r["waiter_ms"] is not None:
            require(0 <= r["waiter_ms"] <= duration, "bad waiter timing")
            if r["logged"]:
                # Each of these three durations was rounded independently to microseconds.
                enter, reply, total = (round(r[k] * 1000) for k in ("waiter_enter_ms", "enter_to_reply_ms", "waiter_ms"))
                require(min(enter, reply) >= 0 and abs(enter + reply - total) <= 1, "bad waiter phases")
        for field in ("attempt_to_tx_ms", "tx_to_input_ms"):
            values = r[field]
            if values is None:
                require(not (r["earlier_tx"] if field == "tx_to_input_ms" else r["tx_count"] > 8),
                        "missing interval distribution")
                continue
            quantiles = [values[k] for k in ("50", "99", "100")]
            require(all(math.isfinite(v) and v >= 0 for v in quantiles) and quantiles == sorted(quantiles),
                    "invalid interval distribution")
        for m in losses:
            sample = check_loss(r, m)
            if sample:
                samples.append(sample)
            if m["window"] and m["post"] is not None:
                stamps.append((r["split"], dict(m["window"], **{k: m[k] for k in
                                                              ("number", "verified", "attempt", "post")})))
    return samples, stamps


def summarize(rows):
    for i, r in enumerate(rows, 1):
        for m in r["losses"]:
            values = check_loss(r, m)
            print(i, "control" if r["hold_ms"] or "send_hold_ms" in r else "regular",
                  m["index"], m["number"], "EOF" if m["eof"] else "other",
                  order.classify(*values) if values else "unknown")
    for logged in (False, True):
        for split in (False, True):
            group = [r for r in rows if r["logged"] == logged and r["split"] == split and r["repeat"]]
            if not group:
                continue
            print("logged" if logged else "ordinary", "split" if split else "whole",
                  {k: sum(r[k] for r in group) for k in ("replies", "failed", "unattempted", "tx_count",
                                                          "earlier_tx", "earlier_input", "overlap")})
            print("median client and server CPU ms, peak KiB, replies/s, p99 reply ms",
                  median(r["client_ms"] for r in group), median(r["server_us"] for r in group) / 1000,
                  median(r["peak_kib"] for r in group),
                  round(median(r["replies"] * 1e9 / r["duration_ns"] for r in group)),
                  median(r["reply_p99_ms"] for r in group))
    print("verified waiters", sum(r["waiter_error"] is None for r in rows), "of", len(rows))


def replay(data):
    samples, stamps = validate(data)
    ordinary = [(m["previous"], m["attempt"], m["window"]["lo"])
                for r in data["runs"] if not r["logged"] and not r["split"]
                for m in r["losses"] if m["window"]]
    print("Lean checked", order.prove(samples, ordinary), "worker intervals")
    print("Floor alone permits selection before attempt / strictly between attempt and earliest TX",
          [order.possible(*times) for times in ordinary])
    tx.prove(stamps, [])
    print("Lean checked", len(stamps), "failed write timestamps and byte IDs")
    rows = data["runs"]
    summarize(rows)
    for r in rows:
        require(r["waiter_tx"] and not r["waiter_error"] and r["tx_count"] == r["replies"] + r["failed"],
                "incomplete timestamps or waiter failure")
        if not r["repeat"]:
            expected = "between" if data["controls"] else "before_attempt"
            samples = [check_loss(r, m) for m in r["losses"]]
            labels = [order.classify(*s) if s else "unknown" for s in samples]
            require(labels == ([] if r["split"] else [expected]) and
                    all(m["number"] == 1 and m["eof"] for m in r["losses"]), "missed held control")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    cli.add_argument("--export", type=Path)
    cli.add_argument("--controls", action="store_true", help="raw delay-inside-send controls")
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    raw = args.path.suffix == ".gz"
    if args.controls and not raw:
        cli.error("the compact record specifies the schedule")
    data = extract(args.path, args.controls) if raw else json.loads(args.path.read_text())
    replay(data)
    if args.export:
        with args.export.open("x") as file:
            print(json.dumps(data, indent=2), file=file)
    if any(r["repeat"] and r["failed"] for r in data["runs"]):
        raise SystemExit("Regular workload lost requests")
