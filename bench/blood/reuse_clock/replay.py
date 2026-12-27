"""Audit the original verdicts, then check which events each machine could observe."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

from tests.server.admission.handover.clock.replay import client_history, ordered, require
from tests.server.admission.handover.window.watch import replay as original
from tests.server.admission.handover.window.watch.batch.replay import sockets
from tests.server.admission.handover.window.watch.batch.qualification.parked.trace import replay as trace
from ..eligibility import replay as fresh
from . import capture, control, recent, trial

HERE = Path(__file__).parent
MS = 1_000_000
ORDINARY = "443a6f193a5321e166f76ca44ace9d837ff77a6dffd27dfa21874edc7f29929d"
PINS = {
    "plain": ORDINARY, "client": ORDINARY,
    "watch": "1b044a4f3b420f0fe3c2c5141f9fb1c8b2b72b2f00901faf9799e5c300d275cb",
    trial.BASE: "b2590bd477da4250d1b530fc47a8ab8c9ffd21f77e24a055507f2884c414d480",
    trial.RETURN: "f549596cca98c398d9c9a8ebfaacbe863c5798f9b25b98ba410c17686d375255",
}


def rows(path):
    with gzip.open(path, "rt") as source:
        yield from map(json.loads, source)


def identity(row, arm):
    require(row["arm"] == arm and row["sha256"] == PINS[arm], "changed build or order")


def check_pause(row, begin, end):
    require(end - begin >= control.HOLD*MS and row["case"] == "crowded", "missing pause")
    wake = row["at_wake"] if "at_wake" in row else row["test"] == "wake"
    span = ("sleep", "wake") if wake else ("queued", "reply")
    first_wake, covered = None, False
    for _, events in row["clients"]:
        for event, stamp, *_ in events:
            require(not begin < stamp < end, "event inside client pause")
            if event == "wake" and (first_wake is None or stamp < first_wake):
                first_wake = stamp
        for a, b in zip(events, events[1:]):
            if (a[0], b[0]) == span and a[1] <= begin and end <= b[1]:
                covered = True
    require(covered and first_wake is not None, "pause outside observed traffic")
    require(first_wake >= end if wake else first_wake <= begin, "wrong pause placement")


def observed(row, decisions, paused=False):
    case = row["case"]
    if paused:
        begin, end = row["pause"]
        check_pause(row, begin, end)
    else:
        require("pause" not in row, "unexpected pause")
    if case == "cost":
        original.check_cost(row)
    else:
        require(row["error"] == trace.cost.violation("crowded", row), "wrong verdict")
    require(row["passed"] is (row["error"] is None), "changed verdict")
    if row["arm"] == "watch":
        admissions, retired = trace.watcher(row["events"], decisions)
        require(all(port in admissions for port, _ in row["clients"]), "missing admission")
        print("watcher", trace.repeated(row, admissions, retired))
    else:
        require(not row["events"], "ordinary listener cannot supply retirement stamps")
    counts, wakes = Counter(), []
    ports = set()
    require(len(row["done"]) == 16 and row["cut"] == 0, "changed client workload")
    for key in ("server_ns", "client_ns", "elapsed_ns", "before_kib", "after_kib", "peak_kib"):
        require(type(row[key]) is int and row[key] > 0, "missing resource observation")
    for (port, events), clock in zip(row["clients"], row["clocks"], strict=True):
        require(port == clock["port"] and port not in ports, "wrong client")
        ports.add(port)
        terminal = events[-1][0]
        allowed = "reply" if case == "cost" else "wake"
        require(terminal in ("announced", "noticed", "lost", allowed), "unfinished stream")
        sends = [i for i, event in enumerate(events) if event[0] == "send"]
        outcome = "lost_new" if terminal == "lost" and len(sends) == 1 else terminal
        client_history(dict(client=events, outcome=outcome))
        for i, (left, right, state) in zip(sends, clock["writes"], strict=True):
            ordered([events[i][1], left, right, events[i+1][1]])
            require(type(state) is int and state != 0, "missing TCP state")
            counts["writes"] += 1
            counts["established"] += state == 1
        for i, (kind, stamp, *args) in enumerate(events):
            if kind in ("reply", "announced"):
                counts["done"] += 1
            if kind == "sleep":
                wakes.append(events[i+1][1] - stamp - args[0])
        counts[outcome] += 1
        if outcome in ("lost", "noticed"):
            if paused and row["arm"] == "watch":
                require(port in retired, "missing retirement")
                ordered([begin, *retired[port], end])
            require(clock["notification"] is not None, "missing notification")
            stamp, kind, closing = clock["notification"]
            require(kind == "eof" and not closing, "no peer EOF witness")
            if outcome == "lost":
                require(events[-2][0] == "queued" and clock["writes"][-1][-1] == 8,
                        "missing CLOSE_WAIT sample")
                ordered([events[-2][1], stamp, events[-1][1]])
                if paused:
                    require(events[-5][0] == "sleep" and events[-5][1] <= begin
                            and end <= events[-4][1], "lost outside wake pause")
            else:
                ordered([events[-3][1], stamp, events[-2][1], events[-1][1]])
                if paused:
                    require(events[-5][0] == "queued" and events[-5][1] <= begin
                            and end <= events[-4][1], "notice outside reply pause")
    for key in ("lost", "lost_new", "noticed", "announced"):
        require(counts[key] == row[key], f"changed {key} count")
    require(counts["done"] == sum(row["done"]) == row["admission"]["count"] + row["reply"]["count"],
            "missing reply")
    require(counts["writes"] == counts["done"] + row["lost"] + row["lost_new"], "write count")
    return counts, max(wakes)


def review(root=HERE):
    decisions, failures = [], []
    for block in (0, 1):
        for row, (case, arm) in zip(rows(root/f"{block}.jsonl.gz"), capture.points(block), strict=True):
            identity(row, arm)
            require((row["block"], row["case"]) == (block, case), "changed workload")
            if arm == "plain":
                original.check_run(row, (block, case, "wide"), {"wide": ORDINARY})
                replies = row["batches"] if case == "crowded" else sum(row["done"])
                wake = None
            else:
                counts, gap = observed(row, decisions)
                replies, wake = counts["done"], round(gap/MS, 3)
            print(block, case, arm, replies, "verified, largest wake lateness ms", wake)
            if not original.passed(case, row):
                failures.append((block, case, arm))
    for row, (arm, wake) in zip(rows(root/"control.jsonl.gz"), control.points(), strict=True):
        identity(row, arm)
        require(row["at_wake"] is wake, "wrong pause")
        observed(row, decisions, True)
        if not row["passed"]:
            failures.append(("control", arm, wake, row["lost"], row["noticed"]))
    for _, line in zip(decisions, trace.thresholds(decisions), strict=True):
        require(line.split()[2] == "true", "ineligible retirement")
    for order in ("first", "reverse"):
        series = trial.points(order == "reverse")
        for row, (test, arm) in zip(rows(root/f"{order}.jsonl.gz"), series, strict=True):
            identity(row, arm)
            require(row["test"] == test, "wrong trial")
            if test in ("wake", "between"):
                observed(row, decisions, True)
                if not row["passed"]:
                    failures.append((order, arm, test, row["lost"], row["noticed"]))
                continue
            if test == "one":
                sockets(dict(row, slots=24, waiting=1), 24, 1)
                require(row["closed"] == [0], "surplus retirement")
            else:
                require(row["phase"] == test and not row["paused"] and not row["events"]
                        and row["policy"] == arm and row["idle_ns"] >= (300+test)*MS, "warmup")
                sockets(row, 8, 8)
            print(order, arm, test, "slowest ms", max(c-a for a, _, c in row["stamps"])/MS)
    review_points = [(1, phase, 8, False, trial.RETURN) for phase in (70, 20)]
    for name, schedule in (("recent", recent.points()), ("review", review_points)):
        for row, point in zip(original.read(root/f"{name}.jsonl"), schedule, strict=True):
            issues = fresh.check(row, point, PINS)
            late = [i+1 for i, (a, _, c) in enumerate(row["stamps"]) if c-a >= trial.prev.WINDOW]
            start, _, end = row["stamps"][-1]
            print(name, point, "eighth ms", (end-start)/MS, "late", late)
            if row["policy"] == trial.RETURN:
                require(start <= row["refresh"] + 150*MS, "outside proof assumptions")
                require(end >= row["refresh"] + 1150*MS, "earlier than conditional minimum")
            if issues:
                failures.append((name, point, issues, late))
    return failures


if __name__ == "__main__":
    missed = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in missed:
        print("FAIL", *failure)
    sys.exit(int(bool(missed)))
