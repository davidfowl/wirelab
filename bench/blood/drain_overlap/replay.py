"""Connect the early handoff to native visits and unchanged client clocks."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..drain_events import replay as prior
from ..drain_events.replay import MS, key, one, previous, require, rows
from .build import ARMS, LEAD
from .capture import schedule

HERE = Path(__file__).parent
PINS = {arm: digest for digest, arm in (line.split() for line in (HERE/"hashes").read_text().splitlines())}
require(set(PINS) == set(ARMS), "build list")
PINS.update(prior.PINS)


def handoff(row):
    events = row["events"]
    marked = row["arm"].startswith(LEAD)
    paused = row["arm"].endswith("_start")
    marks = [e for e in events if e[0] == "L"]
    stalls = [e for e in events if e[0] == "S"]
    require(len(marks) == int(marked) and len(stalls) == int(paused), "intervention")
    require(all(len(e) == 5 and all(type(x) is int for x in e[1:]) for e in marks+stalls), "clock shape")
    # All captures here dispatched the first refreshed owner first.
    # Join order of later returns can differ from both TCP and send order.
    owners = {e[3]: key(e) for e in events if e[0] == "A" and 0 <= e[3] < 8}
    first = owners[0]
    visits = [one([e for e in events if e[0] == "V" and e[3] == 2 and key(e) == owners[i]])[-1]
              for i in range(8)]
    joins = {key(e): e[-1] for e in events if e[0] == "J"}
    pops = {key(e): e[-1] for e in events if e[0] == "P"}
    require(len(joins) == sum(e[0] == "J" for e in events) and joins.keys() == pops.keys()
            and first not in joins, "duplicate or missing owner")
    require(list(joins.values()) == sorted(joins.values()), "join order")
    for i, k in owners.items():
        if k in joins:
            require(row["epoch"]+row["returns"][i][1] <= joins[k] <= pops[k] <= visits[i], "join time")
    begin = row["epoch"] + row["returns"][0][1]
    if marked:
        _, slot, birth, start, end = one(marks)
        require((slot, birth) == first and start >= birth+100*MS and
                begin <= start <= visits[0] and end == start+100*MS, "first marker")
        grant = next(e for e in events if e[0] == "G")
        require(grant[2:4] == [slot, end] and start <= min(joins.values()), "publication handoff")
        # All eight marked traces use the same sample for expiry and
        # dispatch. This is the watch clock, not drain completion.
        predecessor = first
        for g, p in zip((e for e in events if e[0] == "G"),
                        (e for e in events if e[0] == "P"), strict=True):
            drain = one([e for e in events if e[0] == "D" and key(e) == predecessor])
            require(drain[4] == g[1] and drain[-1] <= p[-1], "grant sample")
            predecessor = key(p)
        begin = start
    during = 0
    if paused:
        _, slot, birth, before, after = one(stalls)
        require((slot, birth) == first and begin <= before <= after-35*MS and
                after <= visits[0], "first worker hold")
        during = sum(before <= t <= after for t in joins.values())
    # Reuse the earlier FIFO, seat, deadline, receipt and announcement
    # checks. L and S above belong to this fixture, not a post-pop stall.
    timeline = prior.verify(dict(row, events=[e for e in events if e[0] not in ("L", "S")]))
    return visits[1]-visits[0], during, len(joins), timeline


def trial(row, arm, phase):
    with patch.dict(previous.PINS, PINS):
        result = previous.evaluate(row, (arm, phase, False), True)
    traced = arm.endswith(("_start", "_trace"))
    require(all((field in row) == traced for field in ("epoch", "events", "stamps")), "trace mode")
    if traced:
        prior.budget.receipts(row)
        result["handoff"] = handoff(row)
        result["cost"] = row["server_ns"], row["client_ns"], *row["pss"]
    return result


def record_check(check, row, point):
    try:
        return check(row, point)
    except ValueError as exc:
        if str(exc) != "delivery" or point != (LEAD, 70, 3):
            raise
        # Keep this failed receipt a failure. Confirm the exact clock
        # discrepancy and the independent end-to-end verdict. Do not
        # change the bracket, the data or the original checker.
        begin, sent, lo, hi, peek, end = row["stamps"][-1]
        require(begin <= sent <= peek <= end and begin <= lo <= peek < hi and
                hi-peek == 88730 and previous.qualify.passed(row), "changed receipt failure")
        canonical = json.dumps(row, sort_keys=True, separators=(",", ":")).encode()
        require(sha256(canonical).hexdigest() ==
                "9d909ebc26f5d555a0a0bcc5f7f35562ae2d62289411e7108ea2b27894a71b27",
                "different failed row")
        return {"delivery": "arrival 8 upper bound 88730 ns past peek"}


def replay(path=HERE, repeat=True):
    failed = []
    groups = defaultdict(list)
    cases = [("events", schedule(False)), ("backwards", schedule(True))]
    if repeat:
        cases.append(("repeat/ordinary", schedule(False)[:4]))
    for name, plan in cases:
        for row, (arm, phase) in zip(rows(path/(name+".jsonl")), plan, strict=True):
            result = trial(row, arm, phase)
            if not result["passed"]:
                failed.append((name, arm, phase))
            if "handoff" in result:
                gap, during, joined, (times, _, escaped, retired) = result["handoff"]
                print(name, arm, phase, "worker 2 minus 1 ms", round(gap/MS, 3),
                      "held during/total", during, joined, "last admission/receipt floor/verified ms",
                      [round(t/MS, 3) for t in times[-1]], "cutoff", escaped, "retired newcomers", retired)
            groups[("repeat/" if "/" in name else "")+arm].append(result)
    for arm, group in groups.items():
        previous.summarize(arm, group)
        if "cost" in group[0]:
            server, client, before, after = map(median, zip(*(r["cost"] for r in group), strict=True))
            print("median CPU server/client ms, PSS KiB", server/MS, client/MS, before, after)
    with patch.dict(previous.PINS, PINS):
        failed += previous.bursts(path, LEAD, [(x, x, False) for x in ("first", "reverse")])
        check = previous.queue.check
        with patch.object(previous.queue, "check", lambda row, point: record_check(check, row, point)):
            failed += previous.check_controls(path, LEAD)
        if repeat:
            print("Repeat serial and matrix")
            failed += previous.bursts(path, LEAD, [("repeat/reverse", "reverse", False)])
            with patch.dict(previous.queue.PINS, PINS), patch.object(previous.qualify, "PAIR", LEAD):
                for data, point in zip(rows(path/"repeat/matrix.jsonl"), previous.qualify.points(False), strict=True):
                    issues = previous.queue.check(data, point)
                    if issues:
                        failed.append((LEAD, "repeat/matrix", point, issues))
    return failed


if __name__ == "__main__":
    failures = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for item in failures:
        print("FAIL", *item)
    sys.exit(int(bool(failures)))
