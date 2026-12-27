"""Join client and watcher events by slot plus admission generation. Keep §661 verdicts."""
from collections import defaultdict, deque
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..drain_budget import replay as budget
from ..drain_budget.replay import MS, previous, require, rows
from ..drain_clock.replay import pair
from .build import ARMS
from .capture import schedule

HERE = Path(__file__).parent
PINS = {arm: digest for digest, arm in (line.split() for line in (HERE/"hashes").read_text().splitlines())}
require(set(PINS) == set(ARMS), "build list")
PINS["fifo"] = budget.FIFO


def key(e):
    return tuple(e[1:3])


def one(events):
    require(len(events) == 1, "expected one event")
    return events[0]


def verify(row):
    epoch, events = row["epoch"], row["events"]
    fence = row["arm"].startswith("fence")
    tags = {"A": 4, "W": 3, "J": 5, "P": 6, "G": 7, "V": 4, "S": 4,
            "C": 5, "D": 6, "R": 5, "N": 4, "T": 5}
    require(all(tags.get(e[0]) == len(e)-1 and all(type(x) is int for x in e[1:])
                for e in events), "event shape")
    accepts = pair.accepted(events)
    identities = {(slot, birth): i for slot, birth, i, _ in accepts}
    require(len(identities) == 17, "generation collision")
    observed = defaultdict(list)
    for e in events:
        if e[0] in "WJPVSCDR":
            require(key(e) in identities, "unknown generation")
            observed[e[0], key(e)].append(e)
    # A slot can be admitted three times in a burst. Do not attribute a
    # later retirement of a newcomer to the owner who previously used it.
    occupants = {}
    for slot, birth, i, took in accepts[1:]:
        if i >= 8:
            require(slot in occupants, "unused seat")
            prior = occupants[slot]
            departure = one(observed["D", prior] + observed["R", prior])
            require(departure[-1] <= took, "admission before departure")
        occupants[slot] = slot, birth
    visits = {}
    admission = []
    for slot, birth, i, took in accepts:
        k = slot, birth
        worker = one(observed["W", k])[-1]
        require(birth <= worker, "first worker")
        if i < 8:
            require(worker <= epoch, "refresh")
            if i >= 0:
                visit = one([e for e in observed["V", k] if e[3] == 2])[-1]
                _, attempt, _, verified, announced, _ = row["returns"][i]
                require(epoch + attempt <= visit <= epoch + verified, "return service")
                visits[k] = visit
                if announced:
                    _, _, _, due, wait, closed = one(observed["C", k])
                    _, _, _, deadline, now, before, after = one(observed["D", k])
                    require(wait == 100 and deadline == due and
                            visit <= due-wait*MS <= closed <= before and due <= now <= before <= after,
                            "drain clock")
        else:
            before, _, verified = row["requests"][i-8]
            lo, hi, _ = row["stamps"][i]
            require(epoch+before <= took <= birth <= worker <= epoch+hi and lo <= verified,
                    "connect, accept, visit, receipt")
            admission.append((birth - epoch - before, lo - before, verified - before))
    # Events from other workers can be interleaved, but the due stack is exclusive.
    held, pops, escaped = deque(), [], []
    grant = None
    stop = 0
    preceding = None
    for e in events:
        if e[0] == "J":
            _, _, _, n, until, joined = e
            require(n == len(held) < 7 and grant is None and key(e) in visits and
                    (until <= stop if n else until <= joined + 750*MS), "held count or cutoff")
            held.append(key(e))
            stop = until
        elif e[0] == "G":
            _, sample, place, mark, drain, limit, full, pending = e
            require(held and grant is None and stop == limit and full in (0, 1)
                    and pending in (0, 1), "grant state")
            require(not full or sample >= stop or (not pending and sample >= drain), "early grant")
            if preceding is not None:
                require(mark != 0, "missing publication deadline")
                require(preceding[0] == place, "publication marker")
                if fence:
                    require(mark >= limit, "marker expired before group")
            grant = sample
        elif e[0] == "P":
            _, slot, birth, n, explicit, limit, stamp = e
            require(n == len(held) > 0 and held.popleft() == key(e) and limit == stop, "FIFO pop")
            require(explicit == int(grant is not None) and stamp <= visits[key(e)], "grant or visit")
            if grant is None:
                require(stamp >= stop, "ungated pop before cutoff")
                escaped.append((slot, stamp-stop))
            else:
                require(grant <= stamp, "sample after pop")
            pops.append((slot, birth, stamp, n))
            preceding = key(e) if n > 1 else None
            grant = None
    require(not held and grant is None, "unmatched held report")
    stalls = [e for e in events if e[0] == "S"]
    late = None
    if row["arm"].endswith("_delay"):
        s = one(stalls)
        k = key(s)
        require(len(pops) >= 2 and pops[0][:2] == k and pops[0][3] == 7 and
                pops[0][2] <= s[3] <= s[4] - 35*MS and s[4] <= visits[k], "worker delay")
        late = visits[pops[1][:2]] - visits[k]
    else:
        require(not stalls, "unexpected delay")
    retired = []
    for e in events:
        if e[0] == "R":
            i = identities[key(e)]
            require(e[2] <= e[3] <= e[4] <= e[5], "retirement")
            if i >= 8:
                require(row["newcomers"][i-8][-1] != "ok", "retired yet reused")
                retired.append(i-7)
    return admission, late, escaped, retired


def trial(row, arm, delay):
    traced = arm.endswith(("_delay", "_trace"))
    with patch.dict(previous.PINS, PINS):
        result = previous.evaluate(row, (arm, delay, False), True)
    require(all((field in row) == traced for field in ("epoch", "events", "stamps")), "trace mode")
    if traced:
        budget.receipts(row)
        accepted, gap, expired, retired = verify(row)
        result["timeline"] = accepted, gap, expired, retired
        result["cost"] = row["server_ns"], row["client_ns"], *row["pss"]
    return result


def replay(path=HERE):
    failures = []
    grouped = defaultdict(list)
    cases = [(arm+"-pilot", [(arm, 0)]) for arm in ("fifo_delay", "fence_delay")]
    cases.extend([("events", schedule(False)), ("backwards", schedule(True))])
    for mode, plan in cases:
        for row, (arm, delay) in zip(rows(path/(mode+".jsonl")), plan, strict=True):
            result = trial(row, arm, delay)
            if not result["passed"]:
                failures.append((mode, arm, delay))
            if "timeline" in result:
                times, gap, expired, retired = result["timeline"]
                print(mode, arm, delay, "last accept, first byte lower bound, verified ms",
                      [round(t/MS, 3) for t in times[-1]], "second visit minus first ms",
                      None if gap is None else round(gap/MS, 3),
                      "cutoff (slot, ns past)", expired, "newcomers retired", retired)
            if not mode.endswith("-pilot"):
                grouped[arm].append(result)
    for arm, group in grouped.items():
        previous.summarize(arm, group)
        if "cost" in group[0]:
            server, client, before, after = map(median, zip(*(r["cost"] for r in group), strict=True))
            print("median CPU (server/client ms), PSS (before/after KiB)",
                  round(server/MS, 2), round(client/MS, 2), before, after)
    with patch.dict(previous.PINS, PINS):
        failures += previous.bursts(path, "fence", [(x, x, False) for x in ("first", "reverse")])
        failures += previous.check_controls(path, "fence")
    return failures


if __name__ == "__main__":
    missed = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for item in missed:
        print("FAIL", *item)
    sys.exit(int(bool(missed)))
