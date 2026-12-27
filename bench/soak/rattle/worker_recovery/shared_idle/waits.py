"""Distinguish an expiring wait from a successful release on the same worker."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ..idle_return import trace
from ..keep_one.single import verify_waits
from ..report import require
from ..room.eight.refund.parked.capture import pins

CASES = (("shared", 2), ("both", 1), ("both", 2))


def observe(app, workers):
    original = trace.child

    def launch(command, port, **options):
        require(command[-2] == "1" and command[-3] == str(port), "worker argument")
        return original([*command[:-2], str(workers), command[-1]], port, **options)

    # Same checked 4 MiB fixed body, two quiet gaps, credit replies and EOF.
    with TemporaryDirectory() as root, patch.object(trace, "child", launch):
        folder = Path(root)
        trace.record(app, folder)
        events = []
        for source in sorted(folder.glob("calls.*")):
            if "epoll_wait(" in source.read_text():
                target = folder / str(len(events))
                target.mkdir()
                source.rename(target / "calls.worker")
                events.append(trace.worker_events(target))
        return events


def releases(log):
    # Wait records occur when epoll_wait returns. End a release interval
    # at the next wait. Exclude thread exit after the final bell.
    spans = []
    expired = False
    for event in log:
        if event[0] == "wait":
            _, timeout, result = event
            require((timeout, result) in ((-1, 1), (500, 1), (500, 0)), "wait outcome")
            require(not expired or timeout == -1, "timer repeated")
            expired = result == 0
            if expired:
                spans.append([])
        else:
            op, size = event
            require(op in ("munmap", "madvise") and size > 0, "memory call")
            if expired and op == "munmap":
                spans[-1].append(size)
    require(log and log[-1][0] == "wait" and not expired, "missing final wake")
    return spans


def check(row, arm, workers, digest):
    require((row["arm"], row["workers"], row["sha256"]) == (arm, workers, digest), "trace identity")
    logs = row["logs"]
    require(len(logs) == workers, "missing worker")
    if workers == 1:
        return verify_waits(logs[0], "guard")
    if arm == "shared":
        for log in logs:
            trace.check(log, False)
        return []
    spans = [sizes for log in logs for sizes in releases(log)]
    require(len(spans) >= 2, "missing idle waits")
    require(sum(sizes.count(4608 * 1024) for sizes in spans) == 1, "expected one full unmap")
    return spans


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shared", type=Path)
    parser.add_argument("both", type=Path)
    args = parser.parse_args()
    for arm, workers in CASES:
        app = getattr(args, arm)
        digest, = pins("Rattle", app)
        row = dict(arm=arm, workers=workers, sha256=digest, logs=observe(app, workers))
        require(pins("Rattle", app) == [digest], "changed listener")
        print(json.dumps(row, separators=(",", ":")), flush=True)
        check(row, arm, workers, digest)
