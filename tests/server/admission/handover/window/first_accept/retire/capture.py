"""Keep the original client checks and add one measured delay after waking."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import monotonic_ns, process_time_ns, sleep
from unittest.mock import patch

from bench.library import process_clock
from tests.server.admission.handover.clock.replay import require
from tests.server.admission.handover.run import listener
from ...floor.fresh import exercise
from ...gap.identity import capture

# Return from idle start, delay before handover, pause after wake, all in ms.
CASES = {"shift": (850, 500, 0), "soon": (350, 0, 0), "paused": (650, 500, 600),
         "late": (1250, 500, 0), "absent": (0, 500, 0)}
ARMS = {"stock": 0, "floor": 1, "move": 2}


def schedule(reverse=False):
    rows = [("shift", name) for name in ("ordinary", "stock", "floor", "move", "plain")]
    rows.extend((case, name) for case in ("soon", "no-move") for name in ("stock", "move"))
    rows.extend((case, "move") for case in ("paused", "late", "absent"))
    return list(reversed(rows)) if reverse else rows


def wave(port, case):
    row = dict(passed=False)
    try:
        if case == "no-move":
            exercise(port, False, row)
            row["passed"] = True
            return row
        delay, shift, hold = CASES[case]
        row.update(delay_ms=delay, pause_ms=shift, hold_ms=hold, starts=[], initial=[])
        attempt = capture.reuse

        def measured(client, record):
            sleep(max(0, record["target_ns"] - monotonic_ns()) / 1e9)
            record["awake_ns"] = monotonic_ns()
            if hold:
                sleep(hold / 1000)
            attempt(client, record)

        with patch.object(capture, "reuse", measured):
            row["ports"] = capture.wave(port, row)
        row["passed"] = row["waiter_ok"] and "reuse_error" not in row
    except (OSError, ValueError, AssertionError) as error:
        row["error"] = repr(error)
    return row


def sample(directory, case, name):
    traced = name in ARMS
    program = directory / ("trace" if traced else name) / "examples/blood/probe"
    digest = sha256(program.read_bytes()).hexdigest()
    args = [str(ARMS[name])] if traced else []
    os.sched_setaffinity(0, {1})
    with TemporaryFile() as log:
        with listener(str(program), output=log, arguments=args) as (proc, port):
            require(proc.args[2:] == ["0", "8", *args], "wrong limits")
            os.sched_setaffinity(0, {0})
            clock = process_clock(proc.pid)
            start, cpu, client = monotonic_ns(), clock(), process_time_ns()
            row = wave(port, case)
            row.update(case=case, name=name, start=start, sha256=digest,
                       elapsed_ns=monotonic_ns()-start, server_ns=clock()-cpu, client_ns=process_time_ns()-client)
            require(proc.poll() is None, "listener exited")
        log.seek(0)
        row["events"] = [[kind, *map(int, values)] for kind, *values in (line.decode().split() for line in log)]
    require(sha256(program.read_bytes()).hexdigest() == digest, "changed executable")
    return row


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin 0,1 with assertions")
    failed = False
    for point in schedule(args.reverse):
        row = sample(args.directory.resolve(), *point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not row["passed"]
    sys.exit(int(failed))
