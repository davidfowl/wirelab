"""Replay the two controlled selections without attributing other losses."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import tempfile

from tests.library import busy_timeline as timeline, idle_slots
from .pairs import pairs


def check_other_peers(log, client, waiter, accepted):
    # tests.interop opens a throwaway connection to check startup. The
    # one slot must have been released before serving the incumbent.
    startup = [e for e in log if e.port not in (0, client["port"], waiter["port"])]
    if (len({e.port for e in startup}) != 1 or
            [e.name for e in startup] != ["accept", "idle", "read", "resume", "close", "release"]
            or startup[2].value != 0 or startup[-1].ns > accepted.ns):
        raise ValueError("unexpected startup connection or slot overlap")

    # The launcher terminates the process after the verified GET. Only
    # the teardown suffix can be incomplete. The replied marker can lag
    # client verification since it is logged after the write returns.
    waiting = [e for e in log if e.port == waiter["port"]]
    exchange = ["accept", "idle", "read", "resume", "respond", "replied"]
    tail = ["idle", "read", "resume", "close", "release"]
    if ([e.name for e in waiting[:len(exchange)]] != exchange
            or [e.name for e in waiting[len(exchange):]] != tail[:len(waiting)-len(exchange)]
            or waiting[2].value != len(idle_slots.GET)
            or any(e.value for e in waiting[len(exchange):] if e.name == "read")):
        raise ValueError("incomplete or unexpected queued exchange")
    timeline.ordered(waiting[4].ns, waiter["received"])
    return waiting[0]


def check(row):
    mode, client, waiter = row["mode"], row["client"], row["waiter"]
    if (mode not in ("stale", "race") or len(client["sends"]) != 3
            or len(client["replies"]) != 2 or client["port"] == waiter["port"]):
        raise ValueError("wrong schedule or peer")
    if any(type(port) is not int or not 1 <= port <= 65535 for port in (client["port"], waiter["port"])):
        raise ValueError("invalid client port")
    times = (*client["sends"], *client["replies"], client["eof"],
             waiter["start"], waiter["sent"], waiter["received"])
    if any(type(t) is not int or t <= 0 for t in times):
        raise ValueError("invalid client clock")
    for ns, slot, port, name, value, extra in row["events"]:
        if (any(type(n) is not int for n in (ns, slot, port, value, extra)) or ns <= 0
                or (name == "queued" and (slot, port, value, extra) != (-1, 0, 0, 0))
                or (name != "queued" and (slot != 0 or not 1 <= port <= 65535))):
            raise ValueError("invalid worker event")
    log = sorted((timeline.Event(*e) for e in row["events"]), key=lambda e: e.ns)
    own = [e for e in log if e.port == client["port"]]
    accepted = timeline.connection(own, 1)
    admitted = check_other_peers(log, client, waiter, accepted)
    polls = [e.ns for e in log if e.name == "queued" and (e.slot, e.port) == (-1, 0)]
    expected = Counter(accept=1, idle=3, read=2, resume=2, respond=2, replied=2,
                       candidate=2, read_cancel=1, shutdown=1, close=1, release=1)
    if mode == "stale":
        expected.update(retire=1, reject=1, cancelled=1)
    else:
        expected.update(retire=2, cancelled=2)
    if Counter(e.name for e in own) != expected:
        raise ValueError("incomplete or unexpected worker history")
    (old, poll, first, a), (fresh, later, second, b) = pairs(own, polls)
    if b.name != "retire" or first.extra > fresh.value:
        raise ValueError("expected terminal claim after a new idle wait")

    def at(name):
        return timeline.one(own, name).ns

    initial, follow = (timeline.exchange(own, client, i) for i in range(2))
    ordered = timeline.ordered
    initial_mark, after_first, after_second = [e for e in own if e.name == "idle"]
    if (initial_mark.value != initial_mark.ns // timeline.MS
            or (after_first, after_second) != (old, fresh)
            or any(e.value != len(idle_slots.GET) for e in own if e.name == "read")):
        raise ValueError("expected fresh idle marks and whole-request idle reads")
    ordered(accepted.ns, initial_mark.ns, initial["read"], initial["replied"], old.ns, poll)
    ordered(initial["received"], waiter["start"], waiter["sent"], poll)
    ordered(first.ns, follow["send"], follow["read"], a.ns, later)
    ordered(follow["replied"], fresh.ns, later)
    cancelled = [e.ns for e in own if e.name == "cancelled"]
    if mode == "stale":
        if a.name != "reject" or a.extra != fresh.value:
            raise ValueError("expected failed swap against fresh stamp")
        ordered(fresh.ns, a.ns)
    else:
        if a.name != "retire":
            raise ValueError("expected first swap to succeed")
        ordered(a.ns, cancelled[0], follow["resume"])

    ordered(b.ns, cancelled[-1])
    ordered(b.ns, at("read_cancel"), at("shutdown"), at("close"), at("release"), admitted.ns)
    ordered(follow["received"], client["sends"][2], client["eof"], waiter["received"])
    ordered(at("close"), client["sends"][2])
    return dict(mode=mode, ticks=[old.value, first.extra, fresh.value, second.extra],
                decisions=[a.name, b.name],
                idle_ticks=[first.extra - old.value, second.extra - fresh.value],
                after_close_ms=round((client["sends"][2] - at("close")) / timeline.MS, 3),
                accept_ms=round((admitted.ns - waiter["start"]) / timeline.MS, 3),
                verified_ms=round((waiter["received"] - waiter["start"]) / timeline.MS, 3))


def prove(records):
    # Supply the four samples directly to the executable specification.
    lines = [Path(__file__).with_name("Selection.lean").read_text(), "open RepeatSelection"]
    for record in records:
        if any(type(n) is not int or n < 0 for n in record["ticks"]):
            raise ValueError("expected natural clock samples")
        ticks = " ".join(map(str, record["ticks"]))
        reader = "true" if record["mode"] == "stale" else "false"
        outcomes = ["true" if d == "retire" else "false" for d in record["decisions"]]
        lines.append(f"example : RepeatSelection.run {ticks} {reader} = "
                     f"some ({outcomes[0]}, {outcomes[1]}, .shutdown) := by decide")
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "Replay.lean"
        file.write_text("\n".join(lines) + "\n")
        subprocess.run(["lean", "-DwarningAsError=true", str(file)], check=True, timeout=120)


def replay(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if [r["mode"] for r in rows] != ["stale", "race", "race", "stale"]:
        raise ValueError("missing or reordered launches")
    builds = rows[0]["builds"]
    if (set(builds) != {"Example.dll", "Http11.dll"}
            or any(not re.fullmatch("[0-9a-f]{64}", h) for h in builds.values())
            or any(row["builds"] != builds for row in rows)):
        raise ValueError("expected one build")
    records = [check(row) for row in rows]
    for earlier, later in zip(rows, rows[1:]):
        if earlier["waiter"]["received"] >= later["client"]["sends"][0]:
            raise ValueError("overlapping launches")
    prove(records)
    for record in records:
        print(record)
    print("Lean checked", len(records), "schedules including", len(records), "expected late EOFs")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    replay(cli.parse_args().path)
