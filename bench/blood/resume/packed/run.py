"""Measure plain builds separately from handoff traces on the previous workload."""
from argparse import ArgumentParser
from contextlib import contextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from unittest.mock import patch

from .. import run as previous
from ..run import CASES, observe, replay, require, timing
from .build import BASE, PLAIN, TRACE

HERE = Path(__file__).parent
PINS = dict.fromkeys((*PLAIN, "cursor"), BASE)
INDEPENDENT = "a2f4566a8fff5c4fa599b04691fff175ae0a35c87095c559ac504934903c3a2f"
EVENTS = "824922ec40ecd28722eaed63e9d149cc98e2db81951c3a45ea37d4a8345b1a3f"


def check(rows):
    require([(r["variant"], r["case"]) for r in rows] ==
            [(v, case) for v in TRACE for case in CASES], "schedule")
    builds, wide = {}, {}
    for row in rows:
        arm = row["variant"]
        binary = row["binary"]
        require(row["pin"] == BASE and re.fullmatch("[0-9a-f]{64}", binary)
                and builds.setdefault(arm, binary) == binary, "trace build")
        events = row["events"]
        with patch.dict(replay.CASES, CASES):
            replay.check_head(dict(row, events=[e[:9] for e in events]))
        for i, e in enumerate(events):
            size, layout, (copied, cap) = e[2], e[7:9], e[9:]
            require(layout == ([376, 384] if arm == "cursor" else [368, 376]), "layout")
            require(type(copied) is int and copied in (0, size), "copy size")
            require(type(cap) is int and size <= cap <= max(64, 2*size), "capacity")
            if arm in ("copy", "recopy"):
                require(copied == size, "copy control")
                if arm == "copy":
                    require(cap == max(64, size), "stock capacity")
                else:
                    # The recopy control still rounds in the compaction path.
                    require(cap in (max(64, size), max(64, 1 << (size-1).bit_length())),
                            "recopy capacity")
            else:
                # The pipelined successor here inherits a small allocation.
                require(copied == (size if i == 0 else 0), "handoff copy")
                require(cap == max(64, 1 << size.bit_length()), "rounded capacity")
            key = row["case"], i
            work = e[:7] + e[9:]
            if arm == "cursor":
                wide[key] = work
            elif arm == "packed":
                require(work == wide[key], "different work")
    require(len(set(builds.values())) == len(TRACE), "distinct traces")


def report(root):
    if root == HERE:
        raw = gzip.decompress((root / "events.jsonl.gz").read_bytes())
        require(hashlib.sha256(raw).hexdigest() == EVENTS, "bundled traces")
        lines = raw.splitlines(keepends=True)
        rows = [json.loads(line) for line in lines]
        matched = b"".join(line for line, r in zip(lines, rows, strict=True) if r["variant"] == "packed")
        require(hashlib.sha256(matched).hexdigest() == INDEPENDENT, "packed reproduction")
    else:
        rows = replay.archive(root)
    check(rows)
    for arm in TRACE:
        events = [e for r in rows if r["variant"] == arm for e in r["events"]]
        print(arm, "cuts", len(events), "LF comparisons", sum(e[4] for e in events),
              "copied", sum(e[9] for e in events), "peak capacity", max(e[10] for e in events),
              "guest and slot", *events[0][7:9])


@contextmanager
def plain():
    # Keep the old round order and workload intact. Both cursor launches
    # now use packed. The separate wide trace never enters a timed trial.
    with patch.dict(timing.BUILD, cursor="packed", cursorRepeat="packed"), \
            patch.object(previous, "PINS", PINS), patch.object(previous, "VARIANTS", PLAIN):
        yield


def measurements(root):
    data = previous.measurements(root)
    lines = (root / "guards.log").read_text().splitlines()
    for i in (1, 6):
        require(re.fullmatch(r"half 160 unfinished heads, a new client served [0-9]+ ms after the first",
                             lines[i]) and lines[i+1] == "splits 130 splits", "half and splits")
        # Rounded times only. Exact deadlines are asserted in the live guards.
        wait = re.fullmatch(r"trickle 32 clients, a prompt one waited at most ([0-9]+) ms", lines[i+2])
        end = re.fullmatch(r"deadline ended within ([0-9]+[.][0-9]) s", lines[i+3])
        require(wait and int(wait[1]) <= 1000 and end and 9.8 <= float(end[1]) <= 11.6, "guard result")
    return data


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["observe", "guards", "report", "shared", "apart", "timing"])
    parser.add_argument("root", type=Path, nargs="?")
    parser.add_argument("--only", choices=TRACE)
    args = parser.parse_args()
    action = args.action
    if not __debug__ or (not args.root and action not in ("report", "timing")):
        parser.error("capture needs ROOT and all runs require assertions")
    if args.only and action != "observe":
        parser.error("--only requires observe")
    root = (args.root or HERE).resolve()
    if action == "observe":
        for arm in TRACE:
            if args.only and arm != args.only:
                continue
            for name, heads in CASES.items():
                observe.trial(root, arm, name, heads, PINS)
    elif action == "report":
        report(root)
    else:
        with plain():
            if action == "guards":
                previous.guards(root)
            elif action == "timing":
                previous.summarize(measurements(root))
            else:
                os.sched_setaffinity(0, timing.PLACEMENT[action][0])
                failed = [c for c in timing.cases() if timing.trial(root, action, *c, PINS)]
                if failed:
                    sys.exit(f"missed one-second probe deadline in {failed}")
