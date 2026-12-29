"""Measure one eight-place split run from the first vacancy through admission."""
import argparse
import os
from pathlib import Path

from tests.library.idle_slots import LIMIT
from ...clock.replay import ordered, require
from ..busy import SLOTS
from .capture import sample
from .replay import listeners, split, split_budget


LIMIT_NS = int(LIMIT * 1_000_000_000)


def split_service(waiter, final):
    """Every successful original owner needs its last suffix before release."""
    require(len(final) == SLOTS and all(type(t) is int for t in final), "missing final suffix")
    first = min(final)
    ordered([waiter["start"], waiter["connected"], waiter["sent"], first, waiter["received"]])
    # Lower bound on time at capacity, upper bound on post-vacancy time.
    # Do not subtract sleeps, use the last owner, or start at accept.
    return waiter["received"] - first


def check_service(total, service):
    require(0 <= service <= total, "invalid service time")
    print(f"end-to-end {total} ns ({'met' if total < LIMIT_NS else 'missed'} target), "
          f"service at most {service} ns")
    require(service < LIMIT_NS, "post-capacity deadline")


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
    ordered([row["trace"]["waiter"]["sent"], start + earliest])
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
    checks = []
    if args.ordinary:
        for count in [SLOTS, SLOTS + 1]:
            row = sample(args.ordinary.resolve(), "split", count, "plain")
            [(_, start, _, received)], first = split(row, listeners(row))
            print(f"{count} places, {row['replies']} incumbent replies, {row['sha256']}")
            print("First suffix and waiter total (ns)", first, received - start)
            total = received - start
            # Nine places means immediate capacity, so charge the entire wait.
            if count == SLOTS:
                trace = row["trace"]
                service = split_service(trace["waiter"], [c["sends"][-1] for c in trace["clients"]])
            else:
                service = total
            checks.append((total, service))
    row = sample(args.probe.resolve(), "split", SLOTS, "trace")
    print("Blood diagnostic SHA-256", row["sha256"])
    report = account(row)
    print("Split timing (ns)", report)
    checks.append((report["total"], report["total"] - report["occupied"]))
    for total, service in checks:
        check_service(total, service)
