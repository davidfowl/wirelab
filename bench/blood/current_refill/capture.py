"""One series, one file. Keep raw failures and stop handover at its first failure."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns
from unittest.mock import patch

from ..one_waiter import capture
from ..return_seat import capture as owner
from .build import ARMS


def schedule(order):
    points = [("burst", slots, waiting, arm)
              for slots in (8, 16, 24) for waiting in (0, 1, 2) for arm in ARMS]
    points += [("return", slots, True, arm) for slots in (8, 24) for arm in ARMS[:2]]
    points += [("handover", 8, None, arm) for arm in ARMS[:2]]
    if order == "reverse":
        points.reverse()
    elif order != "forward":
        raise ValueError(order)
    return points


def burst(binary, slots, waiting):
    # Time the client's observations of EOF, not the listener's decisions.
    client = capture.run.Client
    closed = client.closed
    eof = []

    def observe(peer):
        result = closed(peer)
        if result:
            eof.append(monotonic_ns())
        return result

    with patch.object(client, "closed", observe):
        return dict(capture.burst(binary, slots, waiting), eof_ns=eof)


def measure(binary, kind, slots, waiting, arm):
    if kind == "burst":
        return burst(binary, slots, waiting)
    if kind == "handover":
        return capture.handover(binary, None)
    with TemporaryDirectory() as temp:
        probe = Path(temp)/arm/"examples/blood/probe"
        probe.parent.mkdir(parents=True)
        probe.symlink_to(binary)
        return owner.trial(Path(temp), (slots, waiting, arm))


def collect(folder, order):
    cpus = {0, 1}
    capture.require(__debug__ and os.sched_getaffinity(0) == cpus, "use CPUs 0 and 1")
    failed = False
    for kind, slots, waiting, arm in schedule(order):
        os.sched_setaffinity(0, cpus)
        binary = folder/arm
        digest = sha256(binary.read_bytes()).hexdigest()
        row = dict(kind=kind, slots=slots, waiting=waiting, arm=arm, sha256=digest)
        try:
            row.update(measure(binary, kind, slots, waiting, arm))
            capture.require(sha256(binary.read_bytes()).hexdigest() == row["sha256"] == digest,
                            "binary changed")
        except (ValueError, AssertionError, OSError) as error:
            row["error"] = repr(error)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= "error" in row or bool(row.get("result"))
        if "error" not in row:
            if kind == "return":
                failed |= bool(owner.problems(row))
            if kind == "burst":
                failed |= (row["closed"] != list(range(waiting)) or row["reused"] != slots or
                           any(c-a >= capture.run.WINDOW for a, _, c in row["stamps"]))
    return int(failed)


if __name__ == "__main__":
    sys.exit(collect(Path(sys.argv[1]).resolve(), sys.argv[2]))
