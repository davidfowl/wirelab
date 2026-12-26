"""Replay #210 gates and join matched busy claims to the variant's scan clock."""
import argparse
from collections import Counter
import json
from pathlib import Path

from ..batch_limit import report as batch
from . import run


def windows(events):
    """The single watcher logs one ordered pair per outer positive poll."""
    rows = []
    poll = None
    for e in events:
        if e.name not in ("queued", "window"):
            continue
        if (e.slot, e.port) != (-1, 0):
            raise ValueError("unexpected watcher identity")
        if e.name == "queued":
            if poll is not None or e.value or e.extra:
                raise ValueError("unpaired positive poll")
            poll = e.ns
        else:
            if poll is None:
                raise ValueError("window without positive poll")
            rows.append([poll, e.ns, e.value, e.extra])
            poll = None
    if poll is not None:
        raise ValueError("missing window")
    return rows


def check_windows(row):
    """Return (pressure ticks, idle ticks, required ticks) per matched claim."""
    scans = {}
    previous = None
    last = -1
    for poll, logged, start, now in row["windows"]:
        # Negative polls and watcher restarts are not logged. A change of
        # anchor must use this scan's tick, but its cause is unobserved.
        if (any(type(n) is not int or n < 0 for n in (poll, logged, start, now))
                or not last < poll <= logged
                or not poll // batch.MS <= now <= logged // batch.MS
                or start not in (previous, now)):
            raise ValueError("inconsistent pressure scan")
        scans[poll] = logged, start, now
        last, previous = logged, start
    if "pressure" in row and row["pressure"]["poll_ns"] not in scans:
        raise ValueError("missing confirmed pressure scan")

    claims = row["survivors"] + [m["worker"] for m in row["misses"] if "worker" in m]
    seen = {t["index"] for t in claims if "index" in t}
    # A failed request precludes a complete client history, even when
    # the worker that retired the connection could not be identified.
    seen.update(m["index"] for m in row["misses"])
    start, end = row["server"]["start_ns"], row["server"]["end_ns"]
    for t in row["terminal"]:
        if (any(type(v) is not int for v in t.values())
                or t["index"] in seen or not 0 <= t["index"] < batch.retirement.SLOTS
                or t["count"] != batch.retirement.ROUNDS + 1
                or t["mark"] // batch.MS != t["stamp"]
                or not start <= t["replied"] <= t["mark"] <= t["poll"]
                or not start <= t["received"] <= t["poll"] <= t["candidate"] <= t["decision_ns"] <= end):
            raise ValueError("invalid terminal claim")
        seen.add(t["index"])
        claims.append(t)
    if len(claims) != row["retirements"]:
        raise ValueError("incomplete claim accounting")
    # The original replay caps attributed follow-ups only. Last replies
    # compete for that same scan budget at a full listener.
    by_poll = Counter(t["poll"] for t in claims)
    if max(by_poll.values(), default=0) > batch.retirement.SLOTS // 8:
        raise ValueError("combined claims exceed the poll budget")
    result = []
    for t in claims:
        poll = t["poll"]
        if poll not in scans:
            raise ValueError("missing claim scan")
        logged, start, now = scans[poll]
        if (now != t["scan"] or logged > t["candidate"]
                or any(poll < p <= t["candidate"] for p in scans)):
            raise ValueError("claim does not match its scan")
        pressure = now - start
        idle = now - t["stamp"]
        floor = 300 if t["replied"] <= t["mark"] and pressure < 500 else 100
        if idle < floor:
            raise ValueError(f"claim below {floor}-tick floor")
        result.append((pressure, idle, floor))
    return result


def replay(kind, data):
    if kind not in ("idle", "busy") or set(data) != {"stock", "window"}:
        raise ValueError("expected stock and window policies and idle or busy")
    pair = dict(stock=data["stock"], single=data["window"])
    batch.check_builds(pair)
    batch.check_order(kind, pair)
    failed = False
    for arm in ("stock", "window"):
        print(arm, "client and server costs in that order")
        failed |= (batch.busy if kind == "busy" else batch.silent)(data[arm], single=False)
        if kind == "busy" and arm == "window":
            for row in data[arm]["launches"]:
                claims = check_windows(row)
                if claims:
                    print(row["name"], "including", len(row["terminal"]), "terminal claims",
                          "(pressure, idle, floor ticks)", claims)
    if failed:
        raise SystemExit("Loss or incomplete observation retained")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind", choices=("busy", "idle"))
    cli.add_argument("path", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    replay(args.kind, run.extract(args.path, args.kind) if args.path.is_dir()
           else json.loads(args.path.read_text()))
