"""Verify the sockets, clock arithmetic and the narrower claim that a wake advances a scan."""
from pathlib import Path
from statistics import median
import subprocess
import sys

from .. import replay as full
from ..poll import replay as poll
from ...replay import MS, check_run, controls, passed, read, require, verify
from .capture import schedule, WINDOW
from .qualify import cases

HERE = Path(__file__).parent
BUILDS = {
    "fresh": poll.BUILDS["fresh"],
    "fresh_trace": poll.BUILDS["fresh_trace"],
    "wake": "b266815fa033d08f975bbe55856ba5f7df9a8de35cb83aef913bdebb4a68f259",
    "wake_trace": "59bc5a9dcb806c83f11c1547fe01845fd73d1005c0449e4b86264863a489eb38",
}


def arrival(row):
    events = row["events"]
    hints = [e for e in events if e[0] == "E"]
    if row["policy"] == "fresh_trace":
        require(not hints, "unexpected wake")
        return None
    require(len(hints) == 1, "missing or repeated wake")
    hint, = hints
    _, event, due = hint
    previous = [e for e in events if e[0] == "P" and e[1] + 100*MS == due]
    require(len(previous) == 1, "unmatched fallback")
    p, = previous
    notice = next(e[1] for e in events if e[0] == "N")
    turn = next(e[1] for e in events if e[0] == "T")
    require(row["start"] <= event <= notice and p[6] <= event and p[3] == due, "wrong event time")
    return p[1], due, event, notice, turn


def prove(points):
    text = "".join(" ".join(map(str, p)) + "\n" for p in points)
    out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Arrival.lean"],
                                  input=text, text=True, timeout=90)
    for (_, due, _, notice, turn), line in zip(points, out.splitlines(), strict=True):
        require(line == f"{max(due-notice, 0)} {turn-notice-poll.GRACE}", "wrong lead")


def inspect(row, waits, points, observe=arrival):
    point = observe(row)
    if point:
        points.append(point)
    events = [e for e in row["events"] if e[0] != "E"]
    turns = list(poll.trace(dict(row, events=events), waits))
    holds = []
    for stamps, turn, bounds in zip(row["stamps"], turns, row["kernel"], strict=True):
        lo, hi, peek, verified = bounds
        begin, sent, end = [row["start"] + t for t in stamps]
        worker = begin + turn[3] + turn[4]
        require(worker <= lo <= hi <= peek <= verified <= end, "first byte or receipt order")
        if end-verified >= 1050*MS:
            holds.append((verified-begin, end-begin))
    require(len(holds) == int(row["paused"]), "observer delay not observed")
    return turns[0][0], holds


def review(folder, builds=BUILDS, observe=arrival):
    failures, points, waits = [], [], []
    for name in ("first", "reverse", "idle"):
        rows = read(folder/f"{name}.jsonl")
        for row, point in zip(rows, cases(name == "reverse", name == "idle"), strict=True):
            issues = full.audit(row, point, builds.copy())
            if issues:
                failures.append((name, point, issues))
    for row, point in zip(read(folder/"controls.jsonl"), controls.schedule("wake"), strict=True):
        check_run(row, point, builds.copy())
        if not passed(row["case"], row):
            failures.append(("controls", point, row.get("error")))
    for name in ("phase", "phase-reverse"):
        groups = {}
        rows = read(folder/f"{name}.jsonl")
        for row, point in zip(rows, schedule(name == "phase-reverse"), strict=True):
            policy, phase, paused = point
            require((row["policy"], row["phase"], row["paused"]) == point, "wrong phase or observer")
            require("error" not in row and row["idle_ns"] >= (300+phase)*MS, "missing setup")
            late = verify(row, (0, 8, 8, "whole", policy), builds.copy())
            if late:
                failures.append((name, point, [i+1 for i in late]))
            if policy.endswith("_trace"):
                notice, holds = inspect(row, waits, points, observe)
            else:
                require(not row["events"] and not row["kernel"], "changed observer")
                notice, holds = 0, []
            worst = max(c-a for a, _, c in row["stamps"])
            if paused:
                print(name, "paused verified and recorded ms", [round(t/MS, 3) for t in holds[0]])
            else:
                groups.setdefault(policy, []).append((worst/MS, notice/MS, row["stamps"][-1][1]/MS,
                                                       row["server_ns"]/MS, row["client_ns"]/MS, row["pss_kib"][1]))
        for policy, samples in groups.items():
            times, notices, sends, server, driver, memory = zip(*samples)
            print(name, policy, *(round(x, 3) for x in (median(times), max(times), median(notices),
                                                        max(sends), median(server), median(driver), median(memory))))
    prove(points)
    poll.prove(waits)
    print(len(waits), "polls", len(points), "hints", sum(d > n for _, d, _, n, _ in points), "before timer")
    return failures


if __name__ == "__main__":
    failed = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in failed:
        print("FAIL", *failure)
    sys.exit(int(bool(failed)))
