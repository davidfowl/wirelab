"""Check the actual watcher clocks, identities and receipts. Keep every late reply."""
from pathlib import Path
import subprocess
import sys

from .. import replay as wake
from ..known import replay as prior
from ..replay import MS, require, read
from . import capture, returning

HERE = Path(__file__).parent
PINS = {
    "wake": prior.BUILDS["wake"],
    "pair": "03c3fdb83325900cb25760389586aeecb37b92db03d38571beb716b781283640",
    "pair_trace": "c3595f7b5350bf0780b41f21b00c5918ed52baf35b046ad2d1d61160ed9744d2",
    "prior_trace": "74eedc2e24d4414833529c0a69c74f4b80065c3b132ce47b68a0988fc210d4c8",
    "pair_delay_trace": "5d79d0774de61243199dfafa98b6e78c13fa8319e86031e3642eeff13e82e3a9",
    "prior_delay_trace": "f1ab98ac116b0e15e71ac32e493715bad9dcb73aa20c83022fe87ae043993a3a",
}


def accepted(events):
    accepts = [e[1:] for e in events if e[0] == "A"]
    require([a[2] for a in accepts] == list(range(-1, 16)), "wrong client")
    previous = 0
    for _, began, _, took in accepts:
        require(previous < took <= began, "accept clock")
        previous = began
    return accepts


def incomplete(row):
    # The burst driver exits before transferring stamps on a failed keep().
    require(row["error"] == "ValueError: unexpected announced close", "different failure")
    require(not set(row).intersection(("start", "stamps", "closed", "reused", "server_ns")),
            "invented completion")
    accepts = accepted(row["events"])
    require(len(row["kernel"]) == 5 and
            "".join(e[0] for e in row["events"] if e[0] in "NTRF") == "NTRF"*5, "changed prefix")
    # Samples are sorted by client, but the aborted capture has no client
    # stamps. The last three accepts came after all five verifications.
    require(max(k[-1] for k in row["kernel"]) < accepts[14][-1], "ambiguous partial identities")
    for (place, began, _, _), (lo, hi, peek, checked) in zip(accepts[9:14], row["kernel"], strict=True):
        worker, = [e[3] for e in row["events"] if e[:3] == ["W", place, began]]
        require(began <= worker <= lo <= hi <= peek <= checked, "partial clock order")


def trace(row, points, waits):
    paired = row["policy"].startswith("pair")
    controlled = "_delay" in row["policy"]
    events = row["events"]
    require(all(e[0] in "AWNTRPF" and len(e[0]) == 1 for e in events), "unexpected event")
    steps = [e for e in events if e[0] in "NTRF"]
    require("".join(e[0] for e in steps) == "NTRF"*7 + "NTR", "wrong turns")
    accepts = accepted(events)
    require(accepts[8][1] + row["idle_ns"] <= row["start"], "warmup ended too late")
    owners = {(p, b) for p, b, _, _ in accepts[1:9]}
    require({p for p, _ in owners} == set(range(8)), "wrong slots")
    workers, polls = {}, {}
    last = 0
    for tag, *args in events:
        if tag == "W":
            slot, began, worker = args
            require((slot, began) not in workers and worker >= began, "worker clock")
            workers[slot, began] = worker
        if tag == "P":
            scan, sample, due, delay, entered, woke = args
            require(last < scan < sample <= entered <= woke and delay == max(0, due-sample), "poll clocks")
            polls[scan] = args
            waits.append(args[:-1])
            last = woke
    require(len(workers) == 17 and set(workers) == {(p, b) for p, b, _, _ in accepts}, "worker identity")
    floor, saved = 0, []
    for i, ((place, began, _, took), stamps, kernel) in enumerate(
            zip(accepts[9:], row["stamps"], row["kernel"], strict=True)):
        (_, notice, moved), (_, turn, share), (_, slot, owner, check, released) = steps[4*i:4*i+3]
        require(moved == 0 and share == 1 and notice in polls and turn in polls, "changed pressure")
        confirmation = polls[notice]
        due = max(notice + 50*MS, floor) if paired else notice + 50*MS
        require(confirmation[2] == due and max(due, floor, confirmation[-1]) <= turn, "confirmation")
        require(slot == place and (place, owner) in owners, "incumbent")
        owners.remove((slot, owner))
        require(turn <= check <= released <= took <= began <= polls[turn][4], "vacancy order")
        begin, sent, end = [row["start"] + n for n in stamps]
        lo, hi, peek, verified = kernel
        require(begin <= took <= began <= workers[place, began] <= lo <= hi <= peek <= verified <= end,
                "delivery order")
        if i == 7:
            continue
        _, finished, scheduled = steps[4*i+3]
        following = steps[4*i+4][1]
        require(began <= finished <= polls[turn][1] and scheduled == polls[turn][2], "finish order")
        require(max(scheduled, polls[turn][-1]) <= following, "early next look")
        if controlled:
            require(finished-began >= 35*MS and following-scheduled >= 35*MS, "missing delay")
        floor = finished + 100*MS
        if paired:
            require(scheduled == max(finished, notice + 100*MS), "look schedule")
            points.append((notice, finished, following, scheduled, polls[following][2]))
            saved.append(min(following-scheduled, finished+50*MS-scheduled))
        else:
            require(scheduled == finished + 50*MS, "prior schedule")
    if not paired:
        list(wake.poll.trace(dict(row, events=[e for e in events if e[0] != "F"]), []))
    return sum(saved)


def prove(points):
    data = "".join(f"{n} {f} {t}\n" for n, f, t, _, _ in points)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Pair.lean"],
                                     input=data, text=True, timeout=90)
    for point, result in zip(points, output.splitlines(), strict=True):
        require(tuple(map(int, result.split())) == point[3:], "Lean disagrees")


def review(folder=HERE):
    failures, points, waits = [], [], []
    for name in ("first", "reverse"):
        for row, point in zip(read(folder/f"{name}.jsonl"), capture.points(name == "reverse"), strict=True):
            if issues := wake.full.audit(row, point, PINS.copy()):
                failures.append((name, point, issues))
    for row, point in zip(read(folder/"controls.jsonl"), wake.controls.schedule("pair"), strict=True):
        wake.check_run(row, point, PINS.copy())
        if not wake.passed(row["case"], row):
            failures.append(("controls", point, row.get("error")))
    for row, point in zip(read(folder/"returning.jsonl"), returning.schedule(), strict=True):
        require((row["block"], row["policy"]) == point and row["sha256"] == PINS[point[1]], "wrong wave")
        if "error" in row or not returning.verify(row):
            failures.append(("returning", point, row.get("error", "late")))
    for name in ("trace", "trace-reverse"):
        for row, point in zip(read(folder/f"{name}.jsonl"), capture.traces(name == "trace-reverse"), strict=True):
            require((row["policy"], row["phase"], row["paused"]) == point, "unexpected trace")
            if "error" in row:
                incomplete(row)
                failures.append((name, point, wake.verify(row, (0, 8, 8, "whole", point[0]), PINS.copy())))
                continue
            require(row["idle_ns"] >= (300+point[1])*MS, "setup")
            late = wake.verify(row, (0, 8, 8, "whole", point[0]), PINS.copy())
            saved = trace(row, points, waits)
            worst = max(end-begin for begin, _, end in row["stamps"])
            print(name, *point[:2], "worst ms", round(worst/MS, 3), "conditional saving ms", round(saved/MS, 3))
            if late:
                failures.append((name, point, [i+1 for i in late]))
    prove(points)
    wake.poll.prove(waits)
    print(len(points), "paired looks and confirmations,", len(waits), "polls")
    return failures


if __name__ == "__main__":
    failures = review(Path(sys.argv[1]) if len(sys.argv)>1 else HERE)
    for failure in failures:
        print("FAIL", *failure)
    sys.exit(int(bool(failures)))
