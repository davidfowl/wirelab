"""Replay valid requests, the watcher's decisions and the conditional Lean bound."""
import json
from pathlib import Path
from statistics import median
import subprocess
import sys

from ..public_refill.replay import pair
from .capture import EARLY, MS, ORDERED, PLAIN, TRACE, passed, points, require, run

HERE = Path(__file__).parent
PINS = {
    PLAIN: "b2590bd477da4250d1b530fc47a8ab8c9ffd21f77e24a055507f2884c414d480",
    TRACE: "a0de7e030db3c14da4bdb5363aa0f2cf9de5ef85b3a58ef9ff193881d082d639",
    EARLY: "9fadeeba9b1d61ab7f26ebdaf5bad9b6987f19c8b06f917bbbaf3ba9e89c804a",
    ORDERED: "728c250aead6c0ae8237098388522c36db28ac2b37a826ab3c43d8a7e01051c4",
}
ORDERS = ("first", "reverse", "trace", "trace-reverse", "early", "early-reverse", "review", "ordered", "ordered-reverse")


def check(row, point):
    arm, phase, k = point
    require((row["arm"], row["phase"], row["count"]) == point and row["sha256"] == PINS[arm], "identity")
    require("error" not in row and row["reused"] == 8 and row["closed"] == list(range(8)), "reuse")
    require(row["warm"] + phase*MS <= row["refresh"] <= row["oldest"] <= row["start"] - 10*MS, "refresh")
    require(len(row["pss"]) == 2 and min(*row["pss"], row["server_ns"], row["client_ns"]) > 0, "cost")
    require(len(row["returns"]) == k and len(row["stamps"]) == 8, "incomplete burst")
    late = []
    previous = row["start"]
    for i, (begin, sent, lo, hi, peek, end) in enumerate(row["stamps"], 1):
        require(previous <= begin <= sent <= peek <= end and begin <= lo <= hi <= peek, "delivery")
        if end - begin >= run.WINDOW:
            late.append(i)
        previous = sent
    for i, (target, attempt, sent, end, announced, eof) in enumerate(row["returns"]):
        require(target == row["oldest"] + (120+12*i)*MS and previous <= attempt and
                target <= attempt <= sent <= end <= eof and announced is True, "announced close")
        require(eof - attempt < run.WINDOW, "late return")
        previous = eof
    require(passed(row) == (not late), "capture verdict")
    require(("events" in row) == (arm == TRACE), "instrumentation")
    return late


def trace(row):
    k = row["count"]
    events = row["events"]
    require(all(e[0] in ("A", "W", "N", "T", "R") for e in events), "unexpected event")
    accepts = pair.accepted(events)
    workers = {(slot, birth): visit for tag, slot, birth, visit in (e for e in events if e[0] == "W")}
    require(len(workers) == sum(e[0] == "W" for e in events) == len(accepts), "worker count")
    for slot, birth, index, took in accepts:
        visit = workers[slot, birth]
        require(birth <= visit, "worker clock")
        if index < 8:
            require(visit <= row["warm"], "warmup")
        else:
            begin, _, lo, *_ = row["stamps"][index-8]
            require(begin <= took and visit <= lo, "accept to kernel")
    owners, fresh = accepts[1:9], accepts[9:]
    require(sorted(a[0] for a in owners) == sorted(a[0] for a in fresh) == list(range(8)), "turnover")
    for i, reply in enumerate(row["returns"]):
        require(owners[i][0] == fresh[i][0] and reply[3] <= fresh[i][-1], "owner replacement")
    watch = [e for e in events if e[0] in ("N", "T", "R")]
    require([e[0] for e in watch] == list("NTR")*(8-k), "watch sequence")
    if k == 8:
        return None
    moved = watch[0][2]
    if k:
        require(row["returns"][-1][1] <= moved <= fresh[k-1][-1], "last move")
    else:
        require(moved == 0, "unexpected move")
    last = 0
    for i in range(k, 8):
        j = (i-k)*3
        _, notice, move, slot, birth, since, observed = watch[j]
        _, turn, current, share, departures = watch[j+1]
        _, place, began, idle, before, ended = watch[j+2]
        require((slot, birth, since) == (place, began, idle) and [slot, birth] == owners[i][:2]
                and slot == fresh[i][0], "retired owner")
        require(share == 1 and observed == departures == i+1 and move == current == moved, "decision")
        require(row["refresh"] <= since <= row["start"] and since + 100*MS <= notice, "idle age")
        if k:
            require(since <= moved and max(since+600*MS, moved+400*MS) <= notice, "protection")
        require(fresh[i-1][1] <= notice if i else row["start"] <= notice, "early notice")
        require(last + 100*MS <= turn and notice + 50*MS <= turn <= before <= ended <= fresh[i][-1], "turn")
        last = turn
    connect = row["stamps"][-1][0]
    require(connect <= row["refresh"] + 50*MS, "slow setup")
    if k:
        return (k, watch[0][5], moved), last, connect


def certify(samples):
    inputs = "".join(f"{k} {since} {moved}\n" for (k, since, moved), _, _ in samples)
    result = subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE/"Queue.lean"],
                            input=inputs, capture_output=True, text=True, check=True)
    for ((k, _, _), last, start), bound in zip(samples, map(int, result.stdout.splitlines()), strict=True):
        require(bound <= last, "bound exceeds observed turn")
        require(k > 3 or bound >= start + run.WINDOW, "missing necessary miss")
        print("returns", k, "lower ms", (bound-start)/MS, "decision ms", (last-start)/MS)


def review(root=HERE):
    samples, failures, series = [], [], {}
    for order in ORDERS:
        with (root/f"{order}.jsonl").open() as source:
            for row, point in zip(map(json.loads, source), points(order), strict=True):
                late = check(row, point)
                series.setdefault("review" if order == "review" else row["arm"], []).append(row)
                if row["arm"] == TRACE:
                    sample = trace(row)
                    if sample:
                        samples.append(sample)
                    took = pair.accepted(row["events"])[9:]
                    early_miss = [i+1 for i, a in enumerate(took) if a[-1]-row["stamps"][i][0] >= run.WINDOW]
                    print(order, point, "late before accept", early_miss)
                if late:
                    failures.append((order, point[1], point[2], late))
    for arm, rows in series.items():
        print(arm, len(rows), "bursts, late replies",
              sum(s[-1]-s[0] >= run.WINDOW for r in rows for s in r["stamps"]),
              "median CPU ms server/client",
              *(median(r[key] for r in rows)/MS for key in ("server_ns", "client_ns")),
              "median PSS KiB before/after", *(median(r["pss"][i] for r in rows) for i in (0, 1)))
    certify(samples)
    return failures


if __name__ == "__main__":
    missed = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in missed:
        print("FAIL", *failure)
    sys.exit(int(bool(missed)))
