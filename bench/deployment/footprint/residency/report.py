"""Replay socket, mapping and counter checks for the same drained listener."""
from copy import deepcopy
from pathlib import Path
import re
import sys

from ..first_fill.writer.reconnect import report as turnover
from . import maps, run

base = turnover.base
require = turnover.require
HERE = Path(__file__).parent


def check_pins(pins, root):
    require(set(pins) == set(run.ARTIFACTS) and len(set(pins.values())) == len(pins)
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()), "artifacts")
    if root is not None:
        require(pins == run.artifacts(root), "binary changed")


def points(row):
    yield "idle", row["idle"], 0
    for index, group in enumerate(row["cycles"], 1):
        last = index == row["groups"]
        yield "warm", group["warm"], run.driver.PEERS
        yield "end", group["end"], run.driver.PEERS
        if last:
            yield "quiet", group["quiet"], run.driver.PEERS
        yield "drained", group["drained"], 0
        require(not {"collected", "empty_collected"} & group.keys(), "early forced collection")
        extra = {"empty", "empty_ns", "settled", "extra_ns", "after_gc"}
        expected = extra if row["server"] == "stock-probe" else extra - {"after_gc"}
        require(extra & group.keys() == (expected if last else set()), "checkpoint order")
        if last:
            require(type(group["extra_ns"]) is int and group["extra_ns"] >= run.EXTRA_SECONDS * 10**9,
                    "short extra wait")
            yield "empty", group["empty"], 0
            yield "settled", group["settled"], 0
            if "after_gc" in group:
                yield "after_gc", group["after_gc"], 0


def check(pins, rows, root=None):
    check_pins(pins, root)
    # The historical turnover checker requires forced GC with peers present
    # on every probe. Verify our *different* counter schedule first. Project
    # both hosts to ordinary rows only for its HTTP, timing and drain checks.
    plain = deepcopy(rows)
    plan = []
    for row, (batch, count, arm) in zip(plain, run.schedule(), strict=True):
        probe = arm == "stock-probe"
        require(row["server"] == arm, "unexpected arm")
        require(row.pop("config", None) == {"GCConserveMem": "0"} if probe
                else "config" not in row, "GC configuration")
        last = None
        for (name, point, peers), page in zip(points(row), row["maps"], strict=True):
            maps.validate(page)
            # Separate Linux reads round differently and the process runs
            # between them. Flag gross disagreement, never force equality.
            require(abs(point["pss"]["Pss"] - page["total"]) <= 1024, "mapping discrepancy over 1 MiB")
            previous = last
            last = base.snapshot(point, peers, 1, probe, previous, collect=name == "after_gc")
            if probe and name == "end":
                require(last["allocated"] > previous["allocated"], "no allocation during measured GETs")
            point.pop("gc", None)
        row["server"] = "diagnostic" if probe else "stock"
        plan.append((batch, count, row["server"]))
    turnover.validate(plain, plan, {**pins, "diagnostic/Store": pins["stock/Probe"]})


def show(row):
    print(row["batch"], row["groups"], row["server"])
    for (name, point, _), page in zip(points(row), row["maps"], strict=True):
        if name not in ("idle", "quiet", "empty", "settled", "after_gc"):
            continue
        print(" ", name, point["pss"]["Pss"], *(page[k] for k in maps.PARTS),
              *(point["gc"][k] for k in ("used", "lastCommitted", "collections") if "gc" in point))


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    pins, rows = base.read(folder / "trials.jsonl")
    check(pins, rows, Path(sys.argv[2]) if len(sys.argv) > 2 else None)
    turnover.verify(rows)
    print("PSS KiB rollup", *maps.PARTS, "GC used / last committed bytes, collections")
    for row in rows:
        show(row)
