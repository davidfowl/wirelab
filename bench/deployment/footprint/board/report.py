"""Replay TaskBoard GETs against the same turnover gates as the store."""
from functools import partial
from pathlib import Path
import sys
from unittest.mock import patch

from ..after_drain.eof.native import report as native
from ..after_drain.eof.native.report import factors, require
from . import capture
from .capture import ARMS

HERE = Path(__file__).parent


def validate(pins, rows, other, probes):
    # Both apps share the library. Only the driver and library may recur
    # across ordinary and instrumented builds.
    shared = ("client", "stock/Http11.dll")
    require(all(other[k] == pins[k] for k in shared) and
            set(other.values()) & set(pins.values()) == {pins[k] for k in shared},
            "expected common driver and library, separate hosts and executables")
    check = partial(native.validate, seen=set(), arms=ARMS, builds=ARMS[:2])
    with patch.object(native.capture, "validate", capture.validate):
        return check(pins, rows) + check(other, probes, probe=True)


def timed(row):
    # warm follows the first sweep. end precedes the final reuse sweep and close.
    groups = row["cycles"]
    return sum(g["end"]["gc"]["allocated"] - g["warm"]["gc"]["allocated"]
               for g in groups) / sum(g["checked"] for g in groups)


def deadlines(rows):
    """Partition misses using client observations at the original deadline."""
    for lanes in (4, native.PEERS):
        for arm in ARMS:
            points = (p for r in rows if r["arm"] == arm
                      for g in r["cycles"] if g["senders"] == lanes for p in g["progress"])
            gate, queued, writing, waiting, _done, _behind = map(sum, zip(*points, strict=True))
            # Behind is a subset of queued. A completed write leaves the
            # driver waiting for the reply or finishing its checks.
            yield lanes, arm, gate + queued + writing + waiting, gate + queued, writing, waiting


def report(root):
    pins, rows = factors.read(root / "confirm.jsonl")
    other, probes = factors.read(root / "probe.jsonl")
    if root != HERE:
        require(capture.artifacts(root) == pins and capture.artifacts(root, True) == other,
                "different files")
    windows = validate(pins, rows, other, probes)
    factors.replay(windows)
    native.capacity.streaks(windows)
    native.summarize(rows, arms=ARMS)
    print("Senders, build, late GETs, before write, writing, awaiting or checking reply")
    for counts in deadlines(rows):
        print(*counts)
    native.allocations(probes)
    costs = {(r["cycles"][0]["senders"], r["batch"], r["arm"]): timed(r) for r in probes}
    print("Probe senders, batch, timed B/GET stock, cached, delta, change %")
    for lanes in (4, native.PEERS):
        for batch in (1, 2):
            a, b = (costs[lanes, batch, arm] for arm in ARMS[:2])
            print(lanes, batch, *(round(x, 2) for x in (a, b, b - a, 100 * (b / a - 1))))


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
