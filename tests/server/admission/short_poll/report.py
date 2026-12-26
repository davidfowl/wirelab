"""Keep the paired #210 gates and report intervals between positive polls."""
import argparse
import json
from pathlib import Path

from ..batch_limit import report as batch
from . import run


def gaps(row):
    """Return (gap ns, previous poll claimed) for a validated idle launch.

    Adjacent logged positive polls can have unlogged negative polls between
    them. The interval includes watcher work and scheduling delay.
    """
    polls = row["poll_ns"]
    if len(polls) != row["polls"]:
        raise ValueError("duplicate poll timestamp")
    following = dict(zip(polls, polls[1:]))
    successes = set()
    for claim in row["claims"]:
        poll = claim["poll"]
        if poll in following and claim["decision_ns"] >= following[poll]:
            raise ValueError("poll before previous decision completed")
        successes.add(poll)
    # Do not infer an unsuccessful scan from a missing retirement record.
    absent = False if len(row["claims"]) == row["retirements"] else None
    return [(later - poll, True if poll in successes else absent)
            for poll, later in following.items()]


def late_stages(row):
    # A successful response can be read before RespondAsync returns to
    # its caller. Do not require either ordering across the two processes.
    from ..batch_limit.idle import TARGET
    for w in row["waiters"]:
        done = w["replied"]
        if done is None:
            if w["received"] is not None:
                raise ValueError("missing waiter completion")
        elif w["respond"] is None or not w["respond"] <= done <= row["end_ns"]:
            raise ValueError("inconsistent waiter completion")
        if w["received"] is not None and w["received"] - w["start"] >= TARGET:
            yield [round((w[k] - w["start"]) / batch.MS, 3)
                   for k in ("accept", "respond", "replied", "received")]


def describe(data):
    for arm in run.ARMS:
        for row in data[arm]["launches"]:
            for stages in late_stages(row):
                print(arm, row["name"], "late waiter ms to accept, respond, replied, verified", stages)
            values = [(round(ns / batch.MS, 3), success) for ns, success in gaps(row)]
            print(arm, row["name"], "(gap ms, prior poll claimed, None if unknown)", values)


def replay(kind, data):
    if kind not in ("idle", "busy") or set(data) != set(run.ARMS):
        raise ValueError("expected stock and short policies and idle or busy")
    # The single-claim validator retains the 100-tick scan floor on both
    # workloads. The shorter timer changes neither age nor the claim cap.
    print("single in the paired report denotes short")
    try:
        batch.replay(kind, dict(stock=data["stock"], single=data["short"]))
    except SystemExit:
        # The progress gate can fail even when observations are well formed.
        if kind == "idle":
            describe(data)
        raise
    if kind == "idle":
        describe(data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind", choices=("busy", "idle"))
    cli.add_argument("path", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    replay(args.kind, run.extract(args.path, args.kind) if args.path.is_dir()
           else json.loads(args.path.read_text()))
