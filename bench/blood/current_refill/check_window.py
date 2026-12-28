"""Require the original losses and the two distinct late-return controls."""
from collections import Counter
import gzip
import json
import subprocess
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from tests.server.admission.handover import check
from tests.server.admission.handover.clock.replay import client_history, require
from tests.server.admission.handover.window.watch import boundary
from tests.server.admission.handover.window.watch.batch.qualification.parked.trace import replay
from . import build, diagnose, window
from .replay import HERE, PINS, recorded, original

NATIVE = dict(PINS, bounded="158b291fdc7a20f99e2af5c7538764c6a21c2c06dc7445ea0cb22b424d51983f",
              long="d3add09167a4ed8c3b86ed1f42f5a7b538a0dfeaea74b03d2c779f792e3a5f1c")
TRACE = {
    "stock": "a0d3f4be56253febd03d2965761d2ef34f101d4834e65b7ddab66cfd11e68be8",
    "refill": "1c7512ce162a4757226db907841afb6ea1aec46164e0fd12bf9f81765a8c5e78",
    "bounded": "bc3fd0ec80bdadace1203cef3dfa42d14a1c57b6b2a741ecc31cdeec9b4f7b02",
}


def predicates():
    # Compare the actual helper in each archive with the one extracted
    # by watch.boundary for native comparisons against Wait.lean.
    # Both transformations need the same preimage, even after a listener change.
    stock = subprocess.check_output(["git", "show", f"{build.PIN}:src/blood/room.blood"],
                                    cwd=HERE, text=True)
    for name in build.WINDOWS:
        with TemporaryDirectory() as d:
            build.prepare(Path(d), name)
            source = (Path(d)/"src/blood/room.blood").read_text()
            expected = boundary.policy(stock, name)
            require(boundary.function(source, "protected_wait") ==
                    boundary.function(expected, "protected_wait"), "different helper")
            require(source.count("protected_wait(since, moved, now)") == 2, "veto sites")


def diagnostic(rows):
    decisions = []
    for (arm, case), row in zip(diagnose.CASES, rows, strict=True):
        require((row["arm"], row["case"], row["sha256"]) == (arm, case, TRACE[arm]), "trace")
        admitted, retired = replay.watcher(row["events"], decisions)
        outcome = replay.single(row, admitted, retired)
        expected = "retired before target"
        if arm == "bounded" and case == "return":
            expected = "announced on return"
        if case == "paused":
            expected = "late attempt after retirement"
        require(outcome == expected, "unexpected retirement")
    require(replay.thresholds(decisions) == ["100000000 true false false"] * 4 +
            ["100000000 true true false"] * 2, "age or move differs from Lean")


def crowded(row):
    require(row["error"] is None and check.violation("crowded", row) is None, "crowded verdict")
    require(len(row["done"]) == 16 and min(row["done"]) > 0 and row["cut"] == 0, "progress")
    counts = Counter()
    for events in row["clients"]:
        require(events[-1][0] in ("wake", "announced"), "missing final observation")
        client_history(dict(client=events, outcome=events[-1][0]))
        counts.update(event[0] for event in events)
        require(events[3][1] - events[0][1] < 1_000_000_000, "late first reply")
    require(counts["reply"] + counts["announced"] == sum(row["done"]) and
            counts["announced"] == row["announced"], "replies")


def audit(row, arm, case):
    require((row["arm"], row["case"], row["sha256"]) == (arm, case, NATIVE[arm]), "wrong run")
    require("failure" not in row, "interrupted")
    if case == "alone":
        original.sockets(row, 8, 1)
        require(row["closed"] == [0] and row["reused"] == 8 and row["passed"], "no prior move")
        return
    if case == "crowded":
        crowded(row)
        require(row["passed"], "lost reuse")
        return
    replay.clients(row)
    require((row["delay_ms"], row.get("hold_ms", 0)) ==
            replay.WAVES.get(case, (0, 0)), "changed schedule")
    if case == "paused":
        replay.ordered([row["target_ns"], row["awake_ns"], row["awake_ns"] + 600_000_000,
                        row["reuse_send_ns"]])
    late = arm == "long" and case == "quiet"
    lost = case in ("planned", "paused") or (case == "return" and arm in ("stock", "refill"))
    require(row["waiter_ok"] != late and ("reuse_error" in row) == lost, "wrong failure")
    require(row["passed"] == (not late and not lost), "missed control")


def marks(row, order):
    case = row["case"]
    if case not in ("return", "quiet"):
        return
    scenario = 1 if case == "return" else 2
    expected = "holds" if row["passed"] else ("violates reuse" if scenario == 1 else "violates prompt")
    events = [(row["start_ns"], "queued(1)"), (row["received_ns"], "served(1)")]
    if scenario == 1:
        events.append((row["reuse_send_ns"], "asked(2)"))
        if "reuse_reply_ns" in row:
            events.append((row["reuse_reply_ns"], "replied(2)"))
    yield f'trace "{order} {row["arm"]} {case}"'
    yield f"  from scenario {scenario} seed 0"
    yield f"  expect {expected}"
    for stamp, name in sorted(events):
        yield f"  {name} {stamp}"


def pressure():
    arms = [("old", "stock"), ("new", "refill")]
    cases = [(block, jobs, name, arm) for block in (0, 1)
             for jobs in ((0, 4) if not block else (4, 0))
             for name, arm in (arms if not block else arms[::-1])]
    for (block, jobs, name, arm), row in zip(cases, recorded(HERE, "crowd"), strict=True):
        require((row["block"], row["jobs"], row["build"], row["sha256"]) ==
                (block, jobs, name, NATIVE[arm]), "wrong crowded run")
        result = row["result"]
        require(check.violation("crowded", result) is None and result["least"] > 0 and
                result["admission_ms"][-1] < 1000 and not row["selected"], "crowded failure")


def verify():
    pressure()
    predicates()
    diagnostic(recorded(HERE, "diagnostic"))
    for arm, row in zip(diagnose.ORDER, recorded(HERE, "return-check"), strict=True):
        audit(dict(arm=arm, **row), arm, "return")
    for name, reverse in (("forward", False), ("reverse", True)):
        with gzip.open(HERE/f"window-{name}.jsonl.gz", "rt") as f:
            for (arm, case), row in zip(window.schedule(reverse), map(json.loads, f), strict=True):
                audit(row, arm, case)
                yield from marks(row, name)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        with Path(sys.argv[1]).open() as stream:
            diagnostic(map(json.loads, stream))
    else:
        print("\n".join(verify()))
