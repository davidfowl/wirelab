"""Replay the held worker histories and count closures for one waiter."""
import argparse
import json
from pathlib import Path
import re

from tests.library.idle_slots import GET
from ...blood_timing.replay import events, owners, require, stamp
from ..report import ordered, validate_reply
from ..run import MS
from .run import ARMS, schedule

HERE = Path(__file__).parent
GROUP = set(range(1, 9))
OLD, YOUNG = 6, 7


def exchange(own, width):
    # Accept an idle wait before the first read, or a read on entry.
    # These particular captures require a complete GET in one first read.
    if own and own[0].name == "idle":
        own = own[1:]
    require(own and own[0].name == "read" and own[0].value == width, "wrong request input")
    return own[0].ns, own[1:]


def check(row):
    arm = row["arm"]
    peers = events(row["events"])
    require(arm in ARMS and set(peers) == set(range(1, 11)), "wrong policy or peers")
    first, settled, w = row["first"], row["settled"], row["waiter"]
    start = w["start"]
    ordered(first, first + 55 * MS, start, w["connected"])
    validate_reply(w, w["connected"])
    require(w["result"] == "ok", "missing waiter reply")
    ordered(w["done"] + 750 * MS, settled)
    ready = stamp(peers[10], "leave")
    require([e.name for e in peers[10][2:-1]] in ([], ["idle"]),
            "unexpected startup request")
    pressure = owners(peers, start)
    require(set(pressure) == GROUP, "missing incumbents")
    for k in GROUP:
        ordered(ready, stamp(peers[k], "accept"), stamp(peers[k], "enter"), start)
    ordered(first + 25 * MS, stamp(peers[YOUNG], "accept"))
    ordered(first + 40 * MS, stamp(peers[8], "accept"))

    accepted = stamp(peers[9], "accept")
    read, tail = exchange(peers[9][2:-1], len(GET))
    require([e.name for e in tail] in ([], ["idle"]), "extra waiter activity")
    ordered(start, accepted, stamp(peers[9], "enter"), read, w["done"])
    ordered(w["attempt"], read)
    ordered(settled, stamp(peers[9], "leave"))
    for k in GROUP - {OLD, YOUNG}:
        read, tail = exchange(peers[k][2:-1], 1)
        require([e.name for e in tail] in ([], ["idle"]), "unexpected prefix activity")
        ordered(read, start, settled, *(e.ns for e in tail), stamp(peers[k], "leave"))

    closed = row["closed"]
    require(isinstance(closed, list) and all(type(k) is int for k in closed)
            and closed in ([OLD], [YOUNG], [OLD, YOUNG]), "invalid closed indices")
    old, young = pressure[OLD], pressure[YOUNG]
    require(old.name == young.name == "idle", "missing idle waits")
    due = old.ns + 300 * MS
    require(old.ns < young.ns <= start < young.ns + 100 * MS < due, "wrong idle order")
    for k in (OLD, YOUNG):
        own = peers[k][2:-1]
        if k == OLD:
            read, own = exchange(own, len(GET))
            ordered(read, first)
        require(own and own[0] == pressure[k], "wrong wait at pressure")
        leave = stamp(peers[k], "leave")
        if k in closed:
            require([e.name for e in own] == ["idle", "selected", "retire"],
                    "closure without matching retirement")
            idle, selected, retired = own
            floor = 300 if k == OLD and arm != "stock" else 100
            ordered(idle.ns + floor * MS, selected.ns)
            ordered(start, selected.ns, selected.ns + 500 * MS, retired.ns, leave, settled)
            require(set(owners(peers, selected.ns)) == GROUP, "selection without pressure")
        else:
            read, tail = exchange(own[1:], len(GET))
            require([e.name for e in tail] in ([], ["idle"]), "extra survivor activity")
            ordered(settled, read, leave)

    # Earlier due time wins under due, earlier idle stamp under stock/age.
    # Ranked can change its preference while the younger worker is held.
    if arm != "ranked":
        require(closed == ([YOUNG] if arm == "due" else [OLD]), "wrong priority")
    if len(closed) == 2:
        require(stamp(peers[YOUNG], "selected") < due <= stamp(peers[OLD], "selected")
                < stamp(peers[YOUNG], "retire"), "missing overlap across grace floor")
        ordered(stamp(peers[YOUNG], "leave"), accepted, stamp(peers[OLD], "retire"))
    else:
        ordered(stamp(peers[closed[0]], "leave"), accepted)


def replay(path):
    rows = []
    with path.open() as stream:
        builds = json.loads(stream.readline())
        require(set(builds) == set(ARMS) and len(set(builds.values())) == len(ARMS)
                and all(re.fullmatch("[0-9a-f]{64}", h) for h in builds.values()), "invalid builds")
        for (block, arm), row in zip(schedule(), map(json.loads, stream), strict=True):
            require(type(row["block"]) is int and (row["block"], row["arm"]) == (block, arm),
                    "wrong launch order")
            require(row["binary"] == builds[arm], "wrong executable")
            check(row)
            rows.append(row)
    return rows


def report(rows):
    print("policy launches older_only younger_only both")
    for arm in ARMS:
        closed = [r["closed"] for r in rows if r["arm"] == arm]
        print(arm, len(closed), closed.count([OLD]), closed.count([YOUNG]), closed.count([OLD, YOUNG]))
    return int(any(len(r["closed"]) > 1 for r in rows))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path, nargs="?", default=HERE / "results.jsonl")
    raise SystemExit(report(replay(cli.parse_args().path)))
