"""Check each captured schedule, distinguishing loop stalls from client delay."""
import argparse
import csv
from pathlib import Path

from conformance.run import equal
from .run import EXITS, PAYLOAD, PEERS, WINDOW_MS, schedule


def validate(rows, *, drain=False):
    for row, key in zip(rows, schedule(), strict=True):
        build, cause, wait = key
        equal((row["build"], row["cause"], row["wait"]), key, "schedule")
        equal(row["outcome"], EXITS[cause], f"{key} interrupted outcome")
        equal(int(row["completed"]), 1 if drain else 2 * PEERS + 2, f"{key} completed exchanges")
        if cause == "close":
            equal(row["error"], "IOException", "disconnect")
            equal(row["prefix"], "", "no owner reads")
        else:
            if row["error"] not in ("OperationCanceledException", "TaskCanceledException"):
                raise ValueError("wrong cancellation exception")
            if not 0 <= int(row["prefix"]) < len(PAYLOAD):
                raise ValueError("expected incomplete body")
        pool = int(row["pool"])
        if pool not in (0, 1):
            raise ValueError("bad site")
        # These are regression expectations for the recorded hosts. A
        # runtime can choose a worker when the abstract model allows either.
        if build in ("default", "both"):
            equal(pool, 1, f"{key} expected worker")
        if int(row["held_us"]) <= 0:
            raise ValueError("missing pause")
        if drain:
            continue
        equal(int(row["probes"]), PEERS, "probe count")
        equal(int(row["window_ms"]), WINDOW_MS, "unchanged window")
        if not 0 <= int(row["send_us"]) < WINDOW_MS * 1000 <= int(row["held_us"]):
            raise ValueError("late client or early release")
        if int(row["recovery_us"]) < 0:
            raise ValueError("negative recovery")
        # Require a live negative control. A run without the loop stall
        # does not demonstrate that the post-write check matters.
        if cause == "close" and build in ("inline", "success"):
            equal(pool, 0, f"{key} missing inline control")
        stalled = wait == "sync" and not pool
        equal(int(row["complete"]), 0 if stalled else PEERS, f"{key} before release")
        equal(int(row["pending"]), PEERS if stalled else 0, f"{key} outstanding")


def replay(path, drain=False):
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    validate(rows, drain=drain)
    print(path.name, len(rows), "observations")
    if not drain:
        for cause in EXITS:
            subset = [r for r in rows if r["cause"] == cause and r["wait"] == "sync"]
            print(cause, "completed before release", *(f"{r['build']}={r['complete']}" for r in subset))
        print("maximum client send time (µs)", max(int(r["send_us"]) for r in rows))
    print("cancellations resumed on pool", sum(int(r["pool"]) for r in rows if r["cause"] == "cancel"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?")
    parser.add_argument("--drain", action="store_true")
    args = parser.parse_args()
    if args.path:
        replay(args.path, args.drain)
    else:
        for name in ("trials", "progress", "drain"):
            replay(Path(__file__).with_name(name + ".csv"), name == "drain")
