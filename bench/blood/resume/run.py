"""Capture, validate and summarize the combined Blood experiment."""
from argparse import ArgumentParser
import gzip
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from statistics import median
from unittest.mock import patch

from tests.library import slow_heads
from tests.server.partial_heads.cursor import observe, replay, timing
from tests.server.slow_replies.dispatch.report import require
from .build import BASE, VARIANTS

TRACE_SHA256 = "287516b05fea55bfd7af4f84a61eca07c94e06f858101581dde8c5003abf4301"
PINS = dict(copy=BASE, cursor=BASE)
HERE = Path(__file__).parent


# Cut the same maximum-length field at the buffer boundaries. This keeps
# every cut a single positive receive on each design. Fail if TCP splits it.
def aligned():
    head = observe.FIRST + observe.FIELD
    edges = [0, len(observe.FIRST), *(2**i for i in range(6, 14)), len(head)]
    return tuple(head[i:j] for i, j in zip(edges, edges[1:])) + (b"\r", b"\nZ: ", b"z")


CASES = dict(observe.CASES, limit=(aligned(),))


def check(rows):
    require([(r["variant"], r["case"]) for r in rows] ==
            [(v, c) for v in VARIANTS for c in CASES], "schedule")
    builds = {}
    for row in rows:
        variant = row["variant"]
        binary = row["binary"]
        require(row["pin"] == BASE and re.fullmatch("[0-9a-f]{64}", binary)
                and builds.setdefault(variant, binary) == binary, "trace build")
        events = row["events"]
        with patch.dict(replay.CASES, CASES):
            replay.check_head(dict(row, events=[e[:9] for e in events]))
        index = 0
        for parts in CASES[row["case"]]:
            for _ in parts:
                event = events[index]
                index += 1
                length, (guest, slot), (copied, cap) = event[2], event[7:9], event[9:]
                require((guest, slot) == ((368, 376) if variant == "copy" else (376, 384)), "layout")
                require(type(copied) is int and copied in (0, length), "copy size")
                require(type(cap) is int and length <= cap <= max(64, 2*length), "retained capacity")
                if variant in ("copy", "recopy"):
                    require(copied == length, "copy control")
                else:
                    require(cap >= 64 and cap & (cap - 1) == 0, "rounded")
                    # Each first head here starts in an 8 KiB receive buffer.
                    # The small pipelined successor inherits a 64-byte buffer.
                    require(copied == (length if index == 1 else 0), "handoff copy")
                    # The last receive probes even an exactly full block.
                    require(cap == max(64, 1 << length.bit_length()), "probe capacity")
    require(len(set(builds.values())) == len(VARIANTS), "distinct traces")


def report(root):
    if root == HERE:
        trace = gzip.decompress((root / "events.jsonl.gz").read_bytes())
        require(hashlib.sha256(trace).hexdigest() == TRACE_SHA256, "independent capture")
        rows = [json.loads(line) for line in trace.splitlines()]
    else:
        rows = replay.archive(root)
    check(rows)
    for row in rows:
        events = row["events"]
        print(row["variant"], row["case"], "cuts", len(events), "LF comparisons",
              sum(e[4] for e in events), "copied", sum(e[9] for e in events),
              "peak capacity", max(e[10] for e in events), "slot", events[0][8])


def guards(root):
    for variant in VARIANTS[:2]:
        binary = root / "plain" / variant
        print(variant, timing.digest(binary), flush=True)
        with observe.server([str(binary), str(observe.PORT)], observe.PORT):
            for case in (slow_heads.half, slow_heads.splits, slow_heads.trickle, slow_heads.deadline):
                print(case.__name__, case(observe.PORT), flush=True)


def measurements(root):
    data = timing.archive(root)
    timing.check(data, PINS)
    lines = (root / "guards.log").read_text().splitlines()
    require(len(lines) == 10, "guard count")
    for index, arm in enumerate(VARIANTS[:2]):
        name, digest = lines[index*5].split()
        require(name == arm and all(row["binary"] == digest for rows in data.values()
                                    for row in rows if timing.BUILD[row["arm"]] == arm), "guard build")
    return data


def summarize(data):
    timing.report(data, PINS)
    for placement, rows in data.items():
        for case in ("fragments", "prompt"):
            for build in VARIANTS[:2]:
                group = [timing.metrics(row) for row in rows
                         if row["case"] == case and timing.BUILD[row["arm"]] == build]
                print(placement, case, build, "pooled medians",
                      {k: round(median(r[k] for r in group), 2) for k in group[0]})


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["observe", "guards", "report", "shared", "apart", "timing"])
    parser.add_argument("root", type=Path, nargs="?")
    args = parser.parse_args()
    action = args.action
    if not __debug__ or (not args.root and action not in ("report", "timing")):
        parser.error("capture needs ROOT and all runs require assertions")
    root = (args.root or HERE).resolve()
    if action == "guards":
        guards(root)
    elif action == "observe":
        for name in VARIANTS:
            for case, heads in CASES.items():
                observe.trial(root, name, case, heads, PINS)
    elif action == "report":
        report(root)
    elif action == "timing":
        summarize(measurements(root))
    else:
        os.sched_setaffinity(0, timing.PLACEMENT[action][0])
        missed = [c for c in timing.cases() if timing.trial(root, action, *c, PINS)]
        if missed:
            sys.exit(f"missed one-second probe deadline in {missed}")
