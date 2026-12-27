"""Match watch turns to actual sends, grants, visits and original socket results."""
from collections import defaultdict
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..drain_events import replay as prior
from ..drain_events.replay import key, one, previous, require, rows
from ..drain_overlap.replay import PINS as earlier
from .build import ARMS, CANDIDATE
from .capture import MS, schedule

HERE = Path(__file__).parent
PINS = {arm: digest for digest, arm in (line.split() for line in (HERE/"hashes").read_text().splitlines())}
require(set(PINS) == set(ARMS), "build list")
PINS.update(earlier)


def pause_bounds(row):
    asked, stopped, resume, back = row["pause"]
    require(all(type(x) is int for x in row["pause"]) and
            90*MS <= asked <= stopped <= resume <= back and resume >= 138*MS, "pause bounds")
    return [i for i, (_, start, sent, *_) in enumerate(row["returns"]) if stopped <= start <= sent <= resume]


def observe(row):
    events, epoch = row["events"], row["epoch"]
    newcomers = {key(e) for e in events if e[0] == "A" and e[3] >= 8}
    owners = {key(e): e[3] for e in events if e[0] == "A" and 0 <= e[3] < 8}
    visits = {k: one([e for e in events if e[0] == "V" and key(e) == k and e[3] == 2])[-1]
              for k in owners}
    groups = defaultdict(list)
    seen = set()
    prior_turn = epoch
    for e in events:
        if e[0] != "B":
            continue
        require(len(e) == 7 and all(type(x) is int for x in e[1:]), "batch shape")
        _, slot, birth, turn, step, count, limit = e
        k = slot, birth
        # After the second GET, closing a newcomer can also create a
        # used==2 event. Never infer a paired return from that generation.
        if k in newcomers:
            require(turn >= birth and 0 <= step < count and limit in (0, 1, 2), "later report")
            continue
        require(k in owners and k not in seen, "batch owner")
        seen.add(k)
        require(epoch+row["returns"][owners[k]][1] <= turn and prior_turn <= turn <= visits[k]
                and 0 <= step < count and limit in (0, 1, 2),
                "batch clock or limit")
        if "_one_" in row["arm"]:
            require(limit <= 1, "one job")
        if groups[turn]:
            last = groups[turn][-1]
            require(step > last[4] and e[5:] == last[5:], "batch order")
        groups[turn].append(e)
        prior_turn = turn
    require(len(seen) == len(owners) == 8, "batch coverage")
    return groups, owners, visits


def timeline(row, covered):
    events = row["events"]
    # The earlier checker still verifies each admission generation,
    # FIFO, publication, drain interval and per-owner visit.
    result = prior.verify(dict(row, events=[e for e in events if e[0] not in ("B", "L")]))
    groups, owners, visits = observe(row)
    marked = row["arm"].startswith(CANDIDATE)
    joins = [e for e in events if e[0] == "J"]
    pops = [e for e in events if e[0] == "P"]
    require(len(set(map(key, joins))) == len(joins), "duplicate join")
    require([e[-1] for e in joins] == sorted(e[-1] for e in joins), "join order")
    for j, p in zip(joins, pops, strict=True):
        require(key(j) == key(p) and j[-1] <= p[-1] <= visits[key(j)], "held visit")
    records = {key(e): e for e in events if e[0] == "B" and key(e) in owners}
    for j in joins:
        report = records[key(j)]
        start, end = events.index(report), events.index(j)
        require(report[6] and start < end and report[3] <= j[-1]
                and all(e[0] != "B" for e in events[start+1:end]), "join report")
        require(all(e[3] >= j[-1] for e in records.values() if e[3] > report[3]), "join after turn")
    markers = [e for e in events if e[0] == "L"]
    for e in markers:
        require(len(e) == 5 and all(type(x) is int for x in e[1:]) and key(e) in owners, "marker shape")
        _, _, birth, start, end = e
        b = records[key(e)]
        require(b[6] and start >= birth+100*MS and b[3] <= start <= visits[key(e)] and end == start+100*MS
                and events.index(b) < events.index(e), "marker interval")
    require(markers and len(set(map(key, markers))) == len(markers), "missing or repeated marker")
    first = next(iter(groups.values()))
    ids = [owners[key(e)] for e in first]
    limit = first[0][-1]
    require(row["epoch"]+row["pause"][2] <= first[0][3], "poll before resume")
    if "_all_" in row["arm"]:
        require(all(e[-1] in (0, 2) for e in records.values()), "batch capacity")
    together = (len(ids) >= 2 and set(ids[:2]) == {0, 1} and {0, 1} <= set(covered)
                and first[1][4] == first[0][4]+1 and limit != 0)
    gap = None
    if together:
        a, b = first[:2]
        gap = visits[key(b)] - visits[key(a)]
        if marked:
            m = one(markers)
            require(key(m) == key(a), "leader identity")
            j = one([e for e in joins if key(e) == key(b)])
            require(events.index(a) < events.index(m) < events.index(b) < events.index(j)
                    and m[3] <= j[-1] < m[4] and j[3] == 0, "first collection")
            require(pops and key(pops[0]) == key(b), "leader displaced")
    if not marked:
        # A one-job watch hands off the overflow directly. The quick
        # watch pops every ordinary report in reverse collection order.
        expected = first[:1] if limit == 1 else first[::-1]
        require(list(map(key, markers)) == list(map(key, expected)), "control marker order")
        require(events.index(first[-1]) < events.index(markers[0]) and
                [e[3] for e in markers] == sorted(e[3] for e in markers), "control marker timing")
    verify_grants(events, markers[-1], pops, marked)
    return ids, limit, together, gap, len(joins), result


def verify_grants(events, marker, pops, marked):
    grants = [e for e in events if e[0] == "G"]
    require(grants and grants[0][2:4] == [marker[1], marker[4]], "leader publication")
    # A cutoff pop has no grant. Only match explicit grants to drains.
    predecessor = key(marker)
    explicit = [e for e in pops if e[4]]
    require(pops[:len(explicit)] == explicit, "grant after escape")
    for grant, pop in zip(grants, explicit, strict=True):
        # With a pop marker either ordinary worker can win the first claim.
        drains = [e for e in events if e[0] == "D" and e[4] == grant[1]]
        require(len(drains) == 1 and drains[0][-1] <= pop[-1], "grant sample")
        drain = drains[0]
        require(events.index(drain) < events.index(grant) < events.index(pop), "grant order")
        if marked:
            require(key(drain) == predecessor, "grant predecessor")
        predecessor = key(pop)


def trial(row, case):
    arm, phase, pause = case
    with patch.dict(previous.PINS, PINS):
        result = previous.evaluate(row, (arm, phase, False), True)
    require(("pause" in row) == pause, "stop mode")
    traced = arm.endswith("_trace")
    require(all((k in row) == traced for k in ("events", "stamps", "epoch")), "trace mode")
    covered = pause_bounds(row) if pause else []
    result["covered"] = covered
    if traced:
        prior.budget.receipts(row)
        result["timing"] = timeline(row, covered)
        result["cost"] = row["server_ns"], row["client_ns"], *row["pss"]
    return result


def replay(path=HERE):
    failed = []
    grouped = defaultdict(list)
    for mode, cases in (("pilot", schedule(False)[8:10]), ("events", schedule(False)),
                        ("backwards", schedule(True))):
        for row, case in zip(rows(path/(mode+".jsonl")), cases, strict=True):
            result = trial(row, case)
            if not result["passed"]:
                failed.append((mode, *case))
            if case[2] and not {0, 1} <= set(result["covered"]):
                failed.append((mode, *case, "stop missed sends"))
            if "timing" in result:
                ids, limit, together, gap, joined, (times, _, escaped, retired) = result["timing"]
                print(mode, case[0], case[1], "first", ids, "capacity", limit, "during stop",
                      result["covered"], "paired", together, "visit gap ms",
                      None if gap is None else round(gap/MS, 3), "joined", joined,
                      "last admission, receipt floor, verified ms", [round(t/MS, 3) for t in times[-1]],
                      "cutoff", escaped, "retired newcomers", retired)
                if not together:
                    failed.append((mode, *case, "pair not witnessed"))
            if mode != "pilot":
                grouped[case[0], case[2]].append(result)
    for label, group in grouped.items():
        previous.summarize(label, group)
        if "cost" in group[0]:
            server, client, before, after = map(median, zip(*(r["cost"] for r in group), strict=True))
            print("median CPU server/client ms and PSS KiB", server/MS, client/MS, before, after)
    for row, case in zip(rows(path/"repeat/ordinary.jsonl"), schedule(False)[:8], strict=True):
        result = trial(row, case)
        previous.summarize(("repeat", *case), [result])
        if not result["passed"]:
            failed.append(("repeat", *case))
        if case[2] and not {0, 1} <= set(result["covered"]):
            failed.append(("repeat", *case, "stop missed sends"))
    with patch.dict(previous.PINS, PINS):
        failed += previous.bursts(path, CANDIDATE, [("repeat/reverse", "reverse", False)])
        failed += previous.bursts(path, CANDIDATE, [(x, x, False) for x in ("first", "reverse")])
        failed += previous.check_controls(path, CANDIDATE)
    return failed


if __name__ == "__main__":
    failures = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for case in failures:
        print("FAIL", *case)
    sys.exit(int(bool(failures)))
