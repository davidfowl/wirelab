"""Replay paired stock and first-claim launches with the #210 gates."""
import argparse
from collections import Counter
import json
from pathlib import Path

from ..batch_limit import report as batch
from . import run


def first_count(kind, row):
    """Count successes on the earliest successful poll, if identifiable."""
    if kind == "idle":
        claims = row["claims"]
    else:
        # The busy trace projects incumbent retirements only. Without confirmed
        # pressure and complete matching, earlier successes could be invisible.
        if ("pressure" not in row or "inconclusive" in row
                or row["waiter_error"] or any("worker" not in m for m in row["misses"])):
            return None
        claims = row["survivors"] + [m["worker"] for m in row["misses"]]
    if len(claims) != row["retirements"]:
        return None
    counts = Counter(c["poll"] for c in claims)
    return counts[min(counts)] if counts else 0


def replay(kind, data):
    if kind not in ("idle", "busy") or set(data) != set(run.ARMS):
        raise ValueError("expected stock and first policies and idle or busy")
    # Only the pair validators need the old label for the second position.
    pair = dict(stock=data["stock"], single=data["first"])
    batch.check_builds(pair)
    batch.check_order(kind, pair)
    failed = False
    for arm in run.ARMS:
        print(arm, "client and server costs in that order")
        # After a success the candidate uses the ordinary scan budget. The
        # saved rows support the stock cap, not every scan's eligible count.
        failed |= (batch.busy if kind == "busy" else batch.silent)(data[arm], single=False)
        if kind == "idle":
            for row in data[arm]["launches"]:
                if row["sent_by_poll"] != row["count"]:
                    print(arm, row["name"], "incomplete schedule, sends recorded by first poll",
                          row["sent_by_poll"], "of", row["count"], "late replies", row["late"])
        counts = [first_count(kind, row) for row in data[arm]["launches"]]
        print(arm, "claims on first successful poll (None if incomplete)", counts)
        if arm == "first" and any(n is not None and n > 1 for n in counts):
            raise ValueError("multiple claims on first successful poll")
    if failed:
        raise SystemExit("Loss or incomplete observation retained")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind", choices=("busy", "idle"))
    cli.add_argument("path", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    replay(args.kind, run.extract(args.path, args.kind) if args.path.is_dir()
           else json.loads(args.path.read_text()))
