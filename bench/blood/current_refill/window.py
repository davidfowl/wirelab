"""Exercise the second waiter after a handover in ordinary native examples."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from tests.server.admission.handover.window.watch.batch.qualification.parked.trace import capture
from .build import WINDOWS
from .capture import burst

require = capture.require
ARMS = ("stock", "refill", *WINDOWS)


def schedule(reverse):
    points = [(arm, case) for case in ("return", "quiet", "alone") for arm in ARMS]
    points += [("bounded", case) for case in ("planned", "paused", "crowded")]
    return points[::-1] if reverse else points


def observe(binary, case):
    if case == "alone":
        row = burst(binary, 8, 1)
        ok = (row["closed"] == [0] and row["reused"] == 8 and
              row["stamps"][0][2] - row["stamps"][0][0] < 1_000_000_000)
        return dict(row, slots=8, waiting=1, passed=ok)
    if case == "quiet":
        os.sched_setaffinity(0, {0})
        row = dict(delay_ms=0, starts=[], initial=[])
        with capture.listener(str(binary)) as (proc, port):
            require(proc.args[-2:] == ["0", "8"], "wrong limits")
            capture.capture.wave(port, row)
        return dict(row, passed=row["waiter_ok"])
    row = capture.sample(binary, case)
    row.pop("ports", None)
    if case == "crowded":
        # sample computes the existing verdict. Omit ephemeral client ports.
        row["clients"] = [events for _, events in row["clients"]]
    return row


def collect(folder, reverse):
    cpus = {0, 1}
    require(__debug__ and os.sched_getaffinity(0) == cpus, "use CPUs 0 and 1")
    failed = False
    for arm, case in schedule(reverse):
        os.sched_setaffinity(0, cpus)
        binary = folder/arm
        digest = sha256(binary.read_bytes()).hexdigest()
        row = dict(arm=arm, case=case, sha256=digest)
        try:
            row.update(observe(binary, case))
            require(sha256(binary.read_bytes()).hexdigest() == row["sha256"] == digest, "build")
        except (AssertionError, ValueError, OSError) as error:
            row.update(passed=False, failure=repr(error))
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not row["passed"]
    return int(failed)


if __name__ == "__main__":
    _, folder, order = sys.argv
    require(order in ("forward", "reverse"), "order")
    sys.exit(collect(Path(folder).resolve(), order == "reverse"))
