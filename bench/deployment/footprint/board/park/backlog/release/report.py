"""Replay individual dial intervals and the common warmup rule."""
from itertools import chain
from pathlib import Path
from statistics import median
import subprocess
import sys

from .. import report as prior
from ..report import ARMS, PEERS, artifacts, capacity, factors, phases, require, shared
from . import orders

HERE = Path(__file__).parent
ARCHIVE = dict(prior.ARCHIVE, client="9ee50465c450c184fc1254a1f0e4e6da3c04109c09061284d4a540178d4afd33")
SECOND = 1_000_000_000
TARGET = orders.TARGET
LANES = 4


def classify(g):
    elapsed = g["dial_ns"]
    spans = g["dials"]
    require(len(spans) == PEERS, "incomplete dial wave")
    for start, end in spans:
        require(type(start) is int and type(end) is int and 0 <= start <= end <= elapsed,
                "invalid dial interval")

    # Half-open intervals. A worker may start again on the same tick.
    active = []
    for start, end in sorted(spans):
        if start < end:
            active = [t for t in active if t > start] + [end]
            require(len(active) <= LANES, "too many simultaneous dials")

    pending = sum(start > SECOND for start, _ in spans)
    done = sum(end <= SECOND for _, end in spans)
    slow = sum(end - start > SECOND for start, end in spans)
    return pending, PEERS - pending - done, done, slow


def full_until(g):
    """First lane freed after the one-second mark, if all lanes were occupied."""
    finishes = [end for start, end in g["dials"] if start <= SECOND < end]
    return min(finishes) if len(finishes) == LANES else SECOND


def check(pins, rows):
    groups = prior.check(pins, rows)
    seen = set()
    for g in groups:
        permit, released = g["permit_ns"], g["released_ns"]
        require(type(permit) is int and type(released) is int and g["dial_ns"] <= permit
                and max(TARGET, permit) <= released, "invalid warmup order")
        classify(g)
        spans = tuple(sorted(map(tuple, g["dials"])))
        require(spans not in seen, "repeated dial wave")
        seen.add(spans)
    return groups


def verify(groups):
    lines = [" ".join(map(str, chain([g["dial_ns"]], *g["dials"]))) for g in groups]
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Dials.lean"],
                                     input="\n".join(lines) + "\n", text=True, timeout=90)
    actual = [tuple(map(int, line.split())) for line in output.splitlines()]
    require(actual == list(map(classify, groups)), "dial partition disagrees with Lean")
    print(len(groups) * PEERS, "dial classifications counted by group matched Lean")
    orders.judge(orders.render(groups))


def summarize(rows):
    for arm in ARMS:
        groups = [g for r in rows if r["arm"] == arm for g in r["cycles"]]
        counts = list(map(classify, groups))
        slips = [(g["released_ns"] - TARGET) / 1e6 for g in groups]
        print(arm, "permission past target", sum(g["permit_ns"] > TARGET for g in groups),
              "release minus target ms min / median / max",
              *(round(t, 3) for t in (min(slips), median(slips), max(slips))))
        print("  at 1 s pending / active / done, individual durations over 1 s",
              *map(sum, zip(*counts, strict=True)))
        full = [g for g in groups if full_until(g) > SECOND]
        waiting = [classify(g)[0] for g in full]
        print("  all lanes busy at 1 s, pending then, maximum wait to first free lane ms",
              len(full), sum(waiting), round(max((full_until(g) - SECOND for g in full), default=0) / 1e6, 3))
        print("  slow dials by group", *(c[3] for c in counts))
        print("  long waves without slow dials", sum(g["dial_ns"] > SECOND and count[3] == 0
              for g, count in zip(groups, counts, strict=True)))


def report(root):
    pins, rows = factors.read(root / "trials.jsonl")
    require(pins == (ARCHIVE if root == HERE else artifacts(root)), "builds")
    groups = check(pins, rows)
    verify(groups)
    summarize(rows)
    phases.verify(rows)
    with shared.placement("one"):
        factors.replay(groups)
    capacity.streaks(groups)
    print(sum(PEERS + g["checked"] + g["final_checked"] for g in groups), "GETs checked")
    prior.summarize(rows)


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
