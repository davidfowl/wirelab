"""Replay the client and listener histories on one Linux monotonic clock."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from tests.library.idle_slots import LIMIT, SETTLE, IDLE_MS
from tests.server.admission.blood_timing.replay import INPUT, events, owners, require, stamp
from .run import ARMS, CASES, DELAY, MS, schedule


def ordered(*times):
    require(all(type(t) is int and t > 0 for t in times) and list(times) == sorted(times),
            "invalid timing")


def validate_reply(row, lower):
    require(row["result"] in ("ok", "reset", "eof"), "unknown result")
    if row["result"] != "reset":
        require("sent" in row, "missing send")
    ordered(lower, row["attempt"], row.get("sent", row["attempt"]), row["done"])


def reads(own):
    return [e for e in own if e.name in INPUT]


def check(t):
    mixed = t["case"] != "silent"
    returning = t["case"] == "return"
    peers = events(t["events"])
    require(set(peers) == set(range(1, 11)), "wrong number of peers")
    w = t["waiter"]
    start = w["start"]
    ordered(stamp(peers[10], "leave"), start, w["connected"])
    validate_reply(w, w["connected"])
    require(w["result"] == "ok", "missing verified waiter reply")
    accepted = stamp(peers[9], "accept")
    [request] = reads(peers[9])
    ordered(start, accepted, stamp(peers[9], "enter"), request.ns, w["done"])
    ordered(w["attempt"], request.ns)
    ordered(w["done"] + round(SETTLE * 1e9), t["settled"], stamp(peers[9], "leave"))
    pressure = owners(peers, start)
    group = set(range(1, 9))
    require(set(pressure) == group, "expected eight owners at waiter start")
    require(("first" in t) == mixed and ("follow" in t) == returning, "wrong schedule")
    if mixed:
        old, young = pressure[6], pressure[7]
        require(old.name == young.name == "idle", "two waits required")
        ordered(reads(peers[6])[0].ns, t["first"], start)
        ordered(t["first"] + 25 * MS, young.ns, start)
        require(old.ns < young.ns, "wrong initial ages")
        for k in group - {6, 7}:
            require(pressure[k].name == "read" and pressure[k].value == 1, "missing active prefix")
            require(len(reads(peers[k])) == 1, "unexpected prefix exchange")
    else:
        require(all(e.name == "idle" and start - e.ns >= IDLE_MS * MS for e in pressure.values()),
                "ineligible silent incumbent")
        require(pressure[8].ns > max(pressure[i].ns for i in range(1, 8)), "need youngest peer")
    retired = [(k, e) for k, own in peers.items() for e in own if e.name == "retire"]
    require(len(retired) == 1, "expected one retirement")
    victim, lost = retired[0]
    require(victim in group and t["closed"] == [victim - 1], "closure and retirement disagree")
    if mixed:
        require(victim in (6, 7), "retired a prefix")
    else:
        require(victim != 8, "retired youngest silent peer")
    selected = stamp(peers[victim], "selected")
    ordered(start, selected, lost.ns, stamp(peers[victim], "leave"), accepted)
    before = owners(peers, selected - 1)
    require(set(before) == group and before[victim].name == "idle", "selection without pressure")
    # The log follows a scan. Establish whether the two observed waits still
    # match the mixed theorem, without assuming an atomic worker snapshot.
    window = (mixed and before[6] == old and before[7] == young and
              young.ns + IDLE_MS * MS <= selected < old.ns + 300 * MS)
    if mixed and victim == 7 and before[6] == old:
        # No intervening request reset the older wait. Stock and age always
        # count that peer. A logged selection can trail the clock sample.
        require(t["arm"] == "ranked",
                "selected younger despite continuous older priority")
    if window:
        expected_victim = {"stock": 6, "age": None, "ranked": 7}[t["arm"]]
        require(victim == expected_victim, "unexpected selection in mixed window")
    for k in group:
        for e in peers[k]:
            if e.name == "selected":
                floor = 300 if mixed and k == 6 and t["arm"] != "stock" else IDLE_MS
                require(e.ns - e.value >= floor * MS, "early selection")
        if k != victim:
            ordered(t["settled"], stamp(peers[k], "leave"))
        if mixed and k not in (6, 7):
            require(owners(peers, t["settled"])[k] == pressure[k], "prefix completed before release")
        if not mixed or k in (6, 7):
            expected = int(mixed and k == 6) + int(k != victim)
            if returning and k == 6 and t["follow"]["result"] == "ok":
                expected += 1
            require(len(reads(peers[k])) == expected, "unexpected request count")
            if k != victim:
                ordered(t["settled"], reads(peers[k])[-1].ns)
    result = dict(window=window, setup=mixed and start - old.ns >= IDLE_MS * MS,
                  accept=(accepted - start) / MS, reply=(w["done"] - start) / MS,
                  lost_old=int(mixed and victim == 6), late=w["done"] - start >= LIMIT * 1e9)
    if returning:
        f = t["follow"]
        validate_reply(f, start + DELAY)
        ordered(f["done"] + round(SETTLE * 1e9), t["settled"])
        failed = f["result"] != "ok"
        if failed:
            require(victim == 6, "lost reply without matching retirement")
        else:
            ordered(f["attempt"], reads(peers[6])[1].ns, f["done"])
        result.update(failed=failed, prior=failed and lost.ns < f["attempt"],
                      overshoot=(f["attempt"] - start - DELAY) / MS)
    return result


def replay(path):
    with path.open() as stream:
        header = json.loads(next(stream))
        bound = "version" in header
        if bound:
            require(header["version"] == 2 and set(header) == {"version", "builds"}, "unknown format")
        builds = header["builds"] if bound else header
        require(set(builds) == set(ARMS) and len(set(builds.values())) == 3 and
                all(re.fullmatch("[0-9a-f]{64}", s) for s in builds.values()), "invalid builds")
        groups = {(case, arm): [] for case in CASES for arm in ARMS}
        for (block, case, arm), row in zip(schedule(), map(json.loads, stream), strict=True):
            require(type(row["block"]) is int and (row["block"], row["case"], row["arm"]) ==
                    (block, case, arm), "wrong launch order")
            require(("binary" in row) == bound and (not bound or row["binary"] == builds[arm]),
                    "wrong launch binary")
            groups[case, arm].append(check(row))
    return groups


def report(groups):
    print("case arm n median_accept_ms median_reply_ms max_reply_ms mixed_window setup_at_floor late old_closed lost_GET prior_retire")
    failed = False
    for (case, arm), group in groups.items():
        late = sum(r["late"] for r in group)
        losses = sum(r.get("failed", False) for r in group)
        setup = sum(r["setup"] for r in group)
        failed |= late + losses + setup > 0
        replies = [r["reply"] for r in group]
        print(case, arm, len(group), round(median(r["accept"] for r in group), 3),
              round(median(replies), 3), round(max(replies), 3), sum(r["window"] for r in group),
              setup, late, sum(r["lost_old"] for r in group),
              losses, sum(r.get("prior", False) for r in group))
    print("Maximum follow-up attempt overshoot ms",
          round(max(r["overshoot"] for arm in ARMS for r in groups["return", arm]), 3))
    return int(failed)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    raise SystemExit(report(replay(cli.parse_args().path)))
