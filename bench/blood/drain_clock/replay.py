"""Separate deadline, reuse and announcement results. Fail if any original check fails."""
from pathlib import Path
from statistics import median
import subprocess
import sys
from unittest.mock import patch

from ..confirmed_queue import controls, replay as queue
from ..confirmed_queue.replay import rows
from ..public_refill.replay import pair
from ..reuse_clock import replay as reuse
from . import gap, qualify, replacement
from .capture import CONTROL, PAIR, cases, compressed, require, run

HERE = Path(__file__).parent
MS = 1_000_000
PINS = {
    CONTROL: queue.PINS[CONTROL],
    PAIR: "46e795694b4005bb56c9e72c5b28ea4660484d37781b32503d558aff046c538d",
    "rearm_trace": "54e3d2e4789a83c1d828c58681cc1639bb6263fd6a6dc99ed16032cb56f9d555",
    "overlap_trace": "c5c314d67b77a3080d38e8d96e54dfc38791640ae91e52a78e39ed3724835b1f",
}


def trace(row):
    overlap = row["arm"] == "overlap_trace"
    events = row["events"]
    accepts = pair.accepted(events)
    owners, fresh = accepts[1:9], accepts[9:]
    workers = {(e[1], e[2]): e[3] for e in events if e[0] == "W"}
    require(len(workers) == sum(e[0] == "W" for e in events) == 17, "visits")
    require(sorted(a[0] for a in owners) == sorted(a[0] for a in fresh) == list(range(8)), "turnover")
    for slot, birth, index, took in accepts:
        visit = workers[slot, birth]
        require(birth <= visit, "dispatch")
        if index >= 8:
            begin, _, end = row["requests"][index-8]
            require(begin <= took and visit <= end, "admission")
        else:
            require(visit <= row["start"], "warmup")
    require(row["originals"] == ["announced"] + ["closed"]*7, "one released claimant")
    # The probe and teardown may also close. Match the returning owner's generation.
    key = owners[0][:2]
    close, = [e for e in events if e[0] == "C" and e[1:3] == key]
    drain, = [e for e in events if e[0] == "D" and e[1:3] == key]
    _, _, _, due, wait, ended = close
    _, place, _, deadline, now, before, after = drain
    require(wait == 100 and row["returns"][0][1] <= due-wait*MS <= ended <= due, "close")
    require(deadline == due <= now <= before <= after <= fresh[0][-1] and fresh[0][0] == place, "drain")
    scans = [e for e in events if e[0] not in ("A", "W", "C", "D")]
    expected = "NP" + "TR"*7 if overlap else "NTR"*7
    require([e[0] for e in scans] == list(expected), "scan sequence")
    move = scans[0][2]
    require(before <= move <= after, "release clock")
    interval = (25 if overlap else 50)*MS
    seen, previous = [], 0
    for event in scans:
        if event[0] in ("N", "P", "T"):
            _, stamp, moved, since, *rest = event
            spacing = interval if overlap or event[0] == "T" else 0
            require(moved == move and stamp >= max(previous+spacing, since+600*MS, moved+400*MS),
                    "age or spacing")
            previous = stamp
            seen.append(stamp)
    turns = [e for e in scans if e[0] == "T"]
    retired = [e for e in scans if e[0] == "R"]
    for i, (turn, removal) in enumerate(zip(turns, retired, strict=True), 1):
        _, decision, _, idle, share, departures = turn
        _, slot, birth, since, check, end = removal
        require(share == 1 and departures == i+1 and idle == since, "selection")
        require([slot, birth] == owners[i][:2] and fresh[i][0] == slot, "wrong owner")
        require(row["returns"][i][1] <= since <= move, "idle stamp")
        notice = seen[i-1 if overlap else 2*(i-1)]
        require(since+600*MS <= notice <= decision-50*MS, "confirmation")
        require(fresh[i-1][1] <= decision <= check <= end <= fresh[i][-1], "refill order")
    for i, event in enumerate(e for e in scans if e[0] in ("N", "P")):
        first = 0 if overlap else i
        require(event[3:] == [turns[first][3], first+2] and fresh[first][1] <= event[1], "notice")
    latest = max(s[0] for s in row["requests"])
    return (turns[0][3], move, interval), latest, turns[-1][1]


def certify(samples):
    data = "".join(f"{s} {m} {t}\n" for (s, m, t), _, _ in samples)
    out = subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE/"Drain.lean"],
                         text=True, input=data, capture_output=True, check=True)
    bounds = []
    for ((idle, moved, step), start, decision), bound in zip(samples, map(int, out.stdout.split()), strict=True):
        require(bound == max(idle+600*MS, moved+400*MS)+50*MS+6*step <= decision, "last decision")
        bounds.append(bound-start)
    return bounds


def review(root=HERE):
    failures, samples, groups = [], [], {}
    for name in ("control", "candidate", "first", "reverse", "review"):
        points = cases("first" if name == "review" else name)
        for row, (arm, delay, close) in zip(rows(root/f"{name}.jsonl"), points, strict=True):
            require(row["close"] is close and min(*row["pss"], row["client_ns"], row["server_ns"]) > 0, "workload")
            if not compressed.check(row, (arm, delay), PINS[arm]):
                failures.append((name, arm, delay, close))
            if arm.endswith("_trace"):
                samples.append(trace(row))
            else:
                require(not row["events"], "instrumentation")
                groups.setdefault((arm, close), []).append(row)
    print("Trace floors from latest connect (ms)", [x/MS for x in certify(samples)])
    for key, group in groups.items():
        times = [c-a for row in group for a, _, c in row["requests"]]
        print(key, "late", sum(t >= run.WINDOW for t in times), "of", len(times), "worst ms", max(times)/MS,
              "median CPU ms", *(median(r[k] for r in group)/MS for k in ("server_ns", "client_ns")),
              "median PSS KiB", *(median(r["pss"][i] for r in group) for i in (0, 1)))
    for row, during in zip(rows(root/"replacement.jsonl"), replacement.ORDERS, strict=True):
        print("During pause", during, "decision after connect ms", replacement.check(row, during))
    controls.replay(rows(root/"controls.jsonl"), PINS[PAIR])
    for name, protected in (("gap", (False, True)), ("gap_trace", (True,))):
        for row, mode in zip(rows(root/f"{name}.jsonl"), protected, strict=True):
            debug = name == "gap_trace"
            require(row["sha256"] == PINS[PAIR+"_trace" if debug else PAIR] and row["protected"] is mode
                    and ("scans" in row) == debug, "gap identity")
            gap.check(row, mode)
    for row, wake in zip(reuse.rows(root/"paused.jsonl.gz"), (True, False), strict=True):
        require(row["sha256"] == PINS[PAIR] and row["arm"] == PAIR and row["at_wake"] is wake, "pause identity")
        reuse.observed(row, [], paused=True)
        if not row["passed"]:
            failures.append(("pause", wake))
    with patch.dict(queue.PINS, {PAIR: PINS[PAIR]}):
        for name in ("matrix", "back"):
            for row, point in zip(rows(root/f"{name}.jsonl"), qualify.points(name == "back"), strict=True):
                issues = queue.check(row, point)
                if issues:
                    failures.append((name, point, issues))
    return failures


if __name__ == "__main__":
    missed = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in missed:
        print("FAIL", *failure)
    sys.exit(int(bool(missed)))
