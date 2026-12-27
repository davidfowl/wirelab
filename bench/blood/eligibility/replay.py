"""Replay all captures, preserving failures and distinguishing packet and read times."""
from pathlib import Path
from statistics import median
import sys

from tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup.pair import replay as prior
from .capture import failures, MS, recent, require, run, schedule
from .decision import prove, NEVER
from .receipt import PAUSES

HERE = Path(__file__).parent
wake = prior.wake
read = prior.read
PINS = {
    "pair": prior.PINS["pair"],
    "age": "ca4ddd7c2aacd2e1ac4fe31ddbfee4e753e6f26393c67ba88c2d78060c9e4002",
    "age_trace": "5ead44fed7374ece649e5888ccb5b5c58f6a036a621035fbe4959d88a12119c8",
    "age_delay_trace": "851aba2f2405e73ba49ce1beca190ba46694c150d70a4819094ebac68f1290a4",
}


CURRENT = {
    "pair": "89927d8eae71612f12b37166af002f0d7f7214fd9a9de6527932506612bdf24b",
    "age": "31735970854a7499a19619092972e7b657c869e281c047a6143d62374971d455",
}


def check(row, point, pins):
    require(tuple(row[k] for k in ("order", "phase", "waiting", "returning", "policy")) == point
            and row["sha256"] == pins[point[-1]], "wrong trial")
    require(row["warm"] + row["phase"]*MS <= row["refresh"] < row["oldest"]
            and row["oldest"] + 10*MS <= row["ready"] <= row["start"], "warmup order")
    if "error" in row:
        require(row["error"] == "ValueError('unexpected announced close')" and not row["returning"]
                and len(row["pss"]) == 1 and row["waiting"] == len(row["stamps"]) == 8
                and not set(row).intersection(("closed", "reused", "client_ns", "server_ns")),
                "wrong failure")
        sent = row["start"]
        end = row["stamps"][-1][1]
        for i, (begin, put, verified) in enumerate(row["stamps"]):
            require(sent <= begin < put, "failed setup order")
            require((verified is not None and verified > end) if i < 4 else verified is None,
                    "changed verified prefix")
            sent, end = put, verified
        return failures(row)
    require(len(row["pss"]) == 2 and min(row["pss"]) > 0 and
            min(row["server_ns"], row["client_ns"]) > 0, "missing costs")
    stamps = row["stamps"]
    require(len(stamps) == row["waiting"], "missing reply")
    sent = checked = row["start"]
    for begin, put, end in stamps:
        require(sent <= begin < put < end and checked < end, "clock order")
        sent, checked = put, end
    require(sent < stamps[0][2], "read before final send")
    if row["returning"]:
        require(row["oldest"] + 120*MS == row["target"] <= row["awake"]
                and sent <= row["awake"] <= row["attempt"] < row["sent"] <= row["verified"]
                <= checked, "owner clocks")
    return failures(row)


def deadlines(events, decisions, waits):
    polls, times, last, first = {}, set(), 0, 0
    for tag, *args in events:
        require(tag in ("A", "W", "N", "T", "R", "F", "D", "P"), "unexpected event")
        if tag == "P":
            scan, sample, due, delay, entered, woke = args
            require(last < scan < sample <= entered <= woke and delay == max(0, due-sample), "poll clocks")
            polls[scan] = args
            waits.append(args[:-1])
            last = woke
        if tag == "N":
            first = args[0]
        if tag == "D":
            now, since, moved, previous, due = args
            require((since <= now or since == NEVER) and previous == first and now < due <= now+100*MS,
                    "timer inputs")
            require(now not in times and now > last, "duplicate or reordered timer")
            times.add(now)
            decisions.append(args)
    require(times, "no timer sample")
    for event in events:
        if event[0] == "D":
            require(polls[event[1]][2] == event[-1], "unused timer")
    return polls


def trace(row, decisions, waits, paired, pause=None):
    events = row["events"]
    polls = deadlines(events, decisions, waits)
    steps = [e for e in events if e[0] in ("N", "T", "R", "F")]
    count = row["waiting"]
    sequence = "N" if row["returning"] else "NTRF"*(count-1)+"NTR"
    require("".join(e[0] for e in steps) == sequence, "unexpected turns")
    accepts = [e[1:] for e in events if e[0] == "A"]
    workers = {(p, b): w for tag, p, b, w in (e for e in events if e[0] == "W")}
    require(len(workers) == len(accepts) == 9+count == sum(e[0] == "W" for e in events), "wrong workers")
    last = 0
    for slot, began, _, took in accepts:
        require(last < took <= began <= workers[slot, began], "accept order")
        last = began
    owners = {p: b for p, b, _, _ in accepts[1:9]}
    require(set(owners) == set(range(8)) and accepts[8][1] <= row["warm"], "wrong owners")
    require(all(workers[p, b] <= row["warm"] for p, b in owners.items()), "late warm worker")
    if pause is not None:
        require(row["pause_ms"] == pause and len(row["samples"]) == count, "wrong pause")
        prior.accepted(events)
    floor = 0
    for i, ((place, began, _, took), (begin, sent, end)) in enumerate(
            zip(accepts[9:], row["stamps"], strict=True)):
        _, notice, moved = steps[4*i]
        due = max(notice+50*MS, floor)
        worker = workers[place, began]
        require(not moved and polls[notice][2] == due and row["start"] <= notice
                and begin <= took <= began <= worker <= end, "notice or acceptance")
        if row["returning"]:
            require(notice <= row["attempt"] <= row["sent"] < due and place == 0, "return outside grace")
            require(max(row["sent"], polls[notice][-1]) <= took, "early replacement")
            continue
        (_, turn, share), (_, slot, owner, check_at, released) = steps[4*i+1:4*i+3]
        require(share == 1 and place == slot == i and owners.pop(slot) == owner, "retired owner")
        require(max(due, polls[notice][-1]) <= turn <= check_at <= released <= took
                and began <= polls[turn][4], "vacancy order")
        if i+1 < count:
            _, finished, following = steps[4*i+3]
            next_notice = steps[4*i+4][1]
            require(began <= finished <= polls[turn][1] and following == polls[turn][2]
                    and max(following, polls[turn][-1]) <= next_notice, "finish order")
            paired.append((notice, finished, next_notice, following, polls[next_notice][2]))
            floor = finished+100*MS
        if pause is not None:
            before, resumed, lo, hi, peek, verified = row["samples"][i]
            previous = row["stamps"][i-1][2] if i else row["stamps"][-1][1]
            require(previous <= before <= resumed <= peek and worker <= lo <= hi <= peek <= verified <= end,
                    "receipt order")
            if i == 5:
                require(resumed-before >= pause*MS, "missing read pause")
    return any(e[0] == "D" and row["start"] <= e[1] < steps[0][1] and e[-1] < e[1]+100*MS
               for e in events)


def worst(row):
    return max(end-begin for begin, _, end in row["stamps"])


def summary(rows):
    for waiting, returning in ((1, False), (8, False), (1, True)):
        def select(arm):
            return {
                (name, r["order"], r["phase"]): r for name, r in rows
                if (r["policy"], r["waiting"], r["returning"]) == (arm, waiting, returning)
                and "error" not in r and "late setup" not in failures(r)}
        a, b = select("pair"), select("age")
        keys = a.keys() & b.keys()
        print(waiting, returning, "earlier", sum(worst(b[k]) < worst(a[k]) for k in keys), "/", len(keys))
        for arm in (a, b):
            if keys:
                print("median worst ms, server/client ms, final PSS KiB",
                      *[round(median(metric(arm[k]) for k in keys), 3) for metric in (
                          lambda r: worst(r)/MS, lambda r: r["server_ns"]/MS,
                          lambda r: r["client_ns"]/MS, lambda r: r["pss"][-1])])


def review(root=HERE, pins=PINS, plain=False):
    failed, rows, decisions, paired, waits = [], [], [], [], []
    for name in ("first", "reverse"):
        for row, point in zip(read(root/f"{name}.jsonl"), schedule(name == "reverse"), strict=True):
            if issues := wake.full.audit(row, point, pins.copy()):
                failed.append((name, point, issues))
    for row, point in zip(read(root/"controls.jsonl"), wake.controls.schedule("age"), strict=True):
        wake.check_run(row, point, pins.copy())
        if not wake.passed(row["case"], row):
            failed.append(("controls", point, row.get("error")))
    for name in ("recent", "repeat"):
        for row, point in zip(read(root/f"{name}.jsonl"), recent(), strict=True):
            if issues := check(row, point, pins):
                failed.append((name, point, issues))
            rows.append((name, row))
    summary(rows)
    if plain:
        return failed
    active = 0
    for row, point in zip(read(root/"trace.jsonl"), recent(True), strict=True):
        if issues := check(row, point, pins):
            failed.append(("trace", point, issues))
        active += trace(row, decisions, waits, paired)
    print(active, "shortened between start and notice,", len(decisions), "timers, shortened",
          sum(due < now+100*MS for now, _, _, _, due in decisions))
    for index, (row, pause) in enumerate(zip(read(root/"receipt.jsonl"), PAUSES, strict=True)):
        point = index, 70, 8, False, "age_trace"
        if issues := check(row, point, pins):
            failed.append(("receipt", pause, issues))
        trace(row, decisions, waits, paired, pause)
        kernel = max(k[3]-s[0] for k, s in zip(row["samples"], row["stamps"], strict=True))
        print("pause", pause, "kernel upper, verified ms", round(kernel/MS, 3), round(worst(row)/MS, 3))
    for row, phase in zip(read(root/"delay.jsonl"), (0, 40), strict=True):
        require(row["phase"] == phase and not row["paused"] and row["idle_ns"] >= (300+phase)*MS, "setup")
        late = wake.verify(row, (0, 8, 8, "whole", "age_delay_trace"), pins.copy())
        if late:
            failed.append(("delay", phase, [i+1 for i in late]))
        deadlines(row["events"], decisions, [])
        # Route the unchanged paired timing and forced delay checks after verifying the actual binary.
        prior.trace(dict(row, policy="pair_delay_trace", events=[e for e in row["events"] if e[0] != "D"]),
                    paired, waits)
        last = row["start"]+row["stamps"][-1][0]
        began = prior.accepted(row["events"])[-1][1]
        print("delay", phase, "last accept, kernel lower, verified ms",
              *[round(n/MS, 3) for n in (began-last, row["kernel"][-1][0]-last, worst(row))])
    require(prove([p[:-1] for p in decisions]) == [p[-1] for p in decisions], "Lean timer mismatch")
    prior.prove(paired)
    wake.poll.prove(waits)
    print(len(decisions), "timers,", len(paired), "paired looks,", len(waits), "polls")
    return failed


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv)>1 else HERE
    results = review(folder)
    print("1fa39ac0")
    results.extend(("current", *r) for r in review(folder/"current", CURRENT, plain=True))
    for failure in results:
        print("FAIL", *failure)
    sys.exit(int(bool(results)))
