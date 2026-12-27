"""Audit the ordinary outcomes and check conditional bounds only on timed decisions."""
import json
from pathlib import Path
from statistics import median
import subprocess
import sys

from ..announced_turn import replay as prior
from ..announced_turn.capture import MS, require, run
from . import compressed, controls, paused
from .build import CONTROL, REARM, REUSE, SHORT, TRACE
from .capture import cases

HERE = Path(__file__).parent
PINS = {
    CONTROL: prior.PINS[CONTROL],
    SHORT: "2cfea7a038da3843c7d8c772c2687a9228f01e0f4a01f42a470a5d42dd1fa2ac",
    REUSE: "c6e5f835decea461be0443c8c4b505b1786da8e3a24dfeb0ad748de1ee8e2962",
    REARM: "c698758f85adb58b9c2d7ac52c80d0c72d14893dcfb83f8c95fdf2c90a3e9b4d",
    TRACE: "ad69fdf69f39eb20e91c5be30f15dffcda3a5c50752822aa522c5d0ea1158d3d",
}
ORDERS = ("first", "reverse", "repeat", "guard", "guard-reverse", "trace", "rearm", "rearm-reverse")


def check(row, point):
    arm, phase, k = point
    require(row["sha256"] == PINS[arm] and (row["arm"], row["phase"], row["count"]) == point,
            "build or workload")
    require(("events" in row) == (arm == TRACE), "instrumentation")
    require(row["warm"] + phase*MS <= row["refresh"] <= row["oldest"] <= row["start"] - 10*MS, "refresh")
    require(len(row["pss"]) == 2 and min(*row["pss"], row["server_ns"], row["client_ns"]) > 0, "costs")
    require(len(row["stamps"]) == 8 and len(row["returns"]) == k, "incomplete workload")
    previous = row["start"]
    late = []
    for i, (begin, sent, lo, hi, peek, end) in enumerate(row["stamps"], 1):
        require(previous <= begin <= sent <= peek <= end and begin <= lo <= hi <= peek, "delivery")
        if end - begin >= run.WINDOW:
            late.append(i)
        previous = sent
    missing = []
    for i, (target, attempt, sent, end, announced, *eof) in enumerate(row["returns"]):
        require(target == row["oldest"] + (120 + 12*i)*MS and previous <= attempt and
                target <= attempt <= sent <= end, "return order")
        require(type(announced) is bool and len(eof) == int(announced), "EOF count")
        if not announced:
            missing.append(i+1)
        previous = eof[0] if announced else end
        require(end <= previous < attempt + run.WINDOW, "late return")
    problems = {}
    if late:
        problems["late"] = late
    if missing:
        problems["unannounced"] = missing
    if row["closed"] != list(range(8)) or row["reused"] != 8 or "error" in row:
        problems["reuse"] = [row["closed"], row["reused"], row.get("error")]
    return problems


def measured(row):
    k = row["count"]
    events = row["events"]
    accepts = prior.pair.accepted(events)
    owners, fresh = accepts[1:9], accepts[9:]
    visits = {(e[1], e[2]): e[3] for e in events if e[0] == "W"}
    require(sum(e[0] == "W" for e in events) == len(visits) == 17, "worker count")
    require(sorted(a[0] for a in fresh) == sorted(a[0] for a in owners) == list(range(8)), "places")
    for slot, birth, index, took in accepts:
        visit = visits[slot, birth]
        if index < 8:
            require(birth <= visit <= row["warm"], "startup visit")
        else:
            start, _, lo, *_ = row["stamps"][index-8]
            require(start <= took <= birth <= visit <= lo, "delivery order")
    for i, reply in enumerate(row["returns"]):
        require(owners[i][0] == fresh[i][0] and reply[1] <= fresh[i][-1], "announced replacement")
    turns = [e for e in events if e[0] not in ("A", "W")]
    require([e[0] for e in turns] == list("NTR")*(8-k), "incomplete turn")
    moved = turns[0][2]
    require(row["returns"][-1][1] <= moved <= fresh[k-1][-1], "move clock")
    decisions = []
    for j in range(8-k):
        i = j+k
        _, notice, move, since, seen = turns[3*j]
        _, decision, current, idle, share, departures = turns[3*j+1]
        _, slot, birth, stamp, before, ended = turns[3*j+2]
        require(move == current == moved and share == 1 and seen == departures == i+1, "decision")
        require([slot, birth] == owners[i][:2] and fresh[i][0] == slot, "replacement")
        require(row["refresh"] <= since == idle == stamp <= moved, "owner age")
        require(max(since+600*MS, moved+400*MS, fresh[i-1][1]) <= notice, "protected wait")
        require(notice+50*MS <= decision <= before <= ended <= fresh[i][-1], "confirmation")
        decisions.append(decision)
    start = min(s[0] for s in row["stamps"])
    end = max(s[-1] for s in row["stamps"])
    first = max(0, decisions[0] - start - 650*MS)
    extra = sum(b-a-50*MS for a, b in zip(decisions, decisions[1:]))
    finish = end - decisions[-1]
    require(extra >= 0 and finish >= 0, "order")
    return k, first + extra + finish, end - start


def certify(samples):
    data = "".join(f"{k} {cost}\n" for k, cost, _ in samples)
    result = subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE/"Refill.lean"],
                            input=data, capture_output=True, text=True, check=True)
    verdicts = []
    for (k, cost, elapsed), line in zip(samples, result.stdout.splitlines(), strict=True):
        upper, sufficient = line.split()
        require(elapsed <= int(upper) == (20-k)*50*MS+cost, "outside bound")
        require(sufficient == str(cost < k*50*MS).lower(), "wrong budget")
        verdicts.append(sufficient == "true")
    return verdicts


def rows(path):
    with path.open() as source:
        yield from map(json.loads, source)


def review(root=HERE):
    failures, samples, groups = [], [], {}
    for name in ORDERS:
        for row, point in zip(rows(root/f"{name}.jsonl"), cases(name), strict=True):
            arm = point[0]
            problems = check(row, point)
            if problems:
                failures.append((name, point, problems))
            if arm == TRACE:
                samples.append(measured(row))
            groups.setdefault("repeat" if name == "repeat" else arm, []).append(row)
    for arm, group in groups.items():
        times = [(s[-1]-s[0])/MS for r in group for s in r["stamps"]]
        print(arm, len(group), "bursts with complete initial replies, late", sum(t >= 1000 for t in times), "worst ms", max(times),
              "median CPU ms", *(median(r[key] for r in group)/MS for key in ("server_ns", "client_ns")),
              "median PSS KiB", *(median(r["pss"][i] for r in group) for i in (0, 1)))
    for sample, sufficient in zip(samples, certify(samples), strict=True):
        print("trace k, overhead ns, elapsed ns, sufficient", *sample, sufficient)
    for order in ("hold", "close", "review"):
        for i, (row, point) in enumerate(zip(rows(root/f"{order}.jsonl"), compressed.points(), strict=True)):
            if not compressed.check(row, point, PINS[point[0]]):
                failures.append((order, point, i))
    for arm in (CONTROL, SHORT, REUSE, REARM):
        controls.replay(rows(root/f"{arm}-controls.jsonl"), PINS[arm])
    failures.extend(paused.replay(root/"paused.jsonl.gz", PINS))
    failures.extend(paused.replay(root/"rearm-paused.jsonl.gz", PINS, True))
    return failures


if __name__ == "__main__":
    missed = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in missed:
        print("FAIL", *failure)
    sys.exit(int(bool(missed)))
