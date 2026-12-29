"""Eight original split clients or the existing fixed-work GET loop."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

from bench.library import memory, process_clock
from tests.library import idle_slots
from ...clock.replay import require
from ...run import listener
from .. import busy
from ..watch.batch.qualification.parked.trace.capture import repeated, COUNT, cost


def schedule(reverse=False, cost_only=False):
    order = ["plain", "trace"]
    if reverse:
        order.reverse()
    for case, slots in (("split", 8), ("split", 9), ("cost", 8)):
        for name in order:
            if not cost_only or case == "cost":
                yield case, slots, name
        order.reverse()


def split(port):
    row = dict(error=None)
    original = idle_slots.busy

    def save(port, slots, **kwargs):
        # A closing last response can cause the client to connect again
        # before recording its loop time. Capture verification before that.
        kwargs["trace"]["measure_reuse"] = True
        row["trace"] = kwargs["trace"]
        return original(port, slots, **kwargs)

    with patch.object(idle_slots, "busy", save):
        try:
            busy.exercise(port, None, row, True)
        except (AssertionError, OSError, ValueError) as error:
            row["error"] = repr(error)
    return row


def sample(binary, case, slots, name):
    digest = sha256(binary.read_bytes()).hexdigest()
    os.sched_setaffinity(0, {1})
    # The 9-place configuration is a separate capacity control.
    limits = ["0", str(slots)]
    with TemporaryFile() as log, patch.dict(idle_slots.FULL, blood=limits):
        with listener(str(binary), output=log) as (proc, port):
            require(proc.args[-2:] == limits, "wrong listener capacity")
            os.sched_setaffinity(0, {0})
            clock = process_clock(proc.pid)
            before = memory(proc.pid, "smaps_rollup", "Rss")
            begin, cpu, client = monotonic_ns(), clock(), process_time_ns()
            row = split(port) if case == "split" else repeated(port, "cost")
            row.update(case=case, name=name, slots=slots, begin=begin, sha256=digest,
                       server_ns=clock() - cpu, client_ns=process_time_ns() - client,
                       elapsed_ns=monotonic_ns() - begin, before_kib=before,
                       after_kib=memory(proc.pid, "smaps_rollup", "Rss"), peak_kib=memory(proc.pid, "status", "VmHWM"))
            require(proc.poll() is None, "listener ended early")
        log.seek(0)
        row["events"] = [[kind, *map(int, values)] for kind, *values in (line.decode().split() for line in log)]
    require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")
    if case == "cost":
        row["error"] = cost.verdict(row, count=COUNT)
    row["passed"] = row["error"] is None
    return row


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--cost-only", action="store_true")
    args = parser.parse_args()
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to 0,1 with assertions enabled")
    require(idle_slots.FULL["blood"] == ["0", "8"], "expected eight places")
    failed = False
    for case, slots, name in schedule(args.reverse, args.cost_only):
        binary = args.directory.resolve() / name / "examples/blood/probe"
        row = sample(binary, case, slots, name)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not row["passed"]
    sys.exit(int(failed))
