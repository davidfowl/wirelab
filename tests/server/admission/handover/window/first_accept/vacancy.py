"""Measure one eight-place split run from the first vacancy through admission."""
import argparse
import os
from pathlib import Path

from tests.library.idle_slots import LIMIT
from ...clock.replay import ordered, require
from ..busy import SLOTS
from .capture import sample
from .replay import listeners, split, split_budget


def account(row):
    """Only the first accept after eight original owners can use the first vacancy."""
    require(row["slots"] == SLOTS and row["case"] == "split", "wrong workload")
    events, released = [], {}
    for event in row["events"]:
        if event[0] == "A":
            require(len(event) == 6, "missing vacancy clock")
            released[event[3]] = event[-1]
            event = event[:-1]
        events.append(event)
    accepted = listeners(dict(row, events=events))
    [(port, start, _, received)], earliest = split(row, accepted)
    # After the startup probe and the incumbents, the waiter must be next.
    require(list(accepted).index(port) == SLOTS + 1, "intervening admission")
    _, took, admitted, visit = accepted[port]
    free = released[port]
    ordered([start, start + earliest, free, took, admitted, visit, received])
    return dict(split_budget(row["trace"]), occupied=free - start,
                free_to_accept=admitted - free, accept_to_worker=visit - admitted,
                worker_to_receipt=received - visit, total=received - start)


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to 0,1 with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("--ordinary", type=Path, help="also measure a plain build at eight and nine places")
    args = parser.parse_args()
    totals = []
    if args.ordinary:
        for count in [SLOTS, SLOTS + 1]:
            row = sample(args.ordinary.resolve(), "split", count, "plain")
            [(_, start, _, received)], first = split(row, listeners(row))
            print(f"{count} places, {row['replies']} incumbent replies, {row['sha256']}")
            print("First suffix and waiter total (ns)", first, received - start)
            totals.append(received - start)
    row = sample(args.probe.resolve(), "split", SLOTS, "trace")
    print("Blood diagnostic SHA-256", row["sha256"])
    report = account(row)
    print("Split timing (ns)", report)
    totals.append(report["total"])
    if max(totals) >= LIMIT * 1_000_000_000:
        raise SystemExit("FAIL admission deadline")
