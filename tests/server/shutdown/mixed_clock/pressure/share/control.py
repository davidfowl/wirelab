"""Keep the client deadline fixed while moving the server's grace interval."""
import os
from pathlib import Path
import sys
from time import monotonic_ns, sleep
from unittest.mock import patch

from ...replay import SECOND, ordered, require
from ...runtime_async.report import replay
from ...runtime_async.report.capture import affinity, identity, shutdown, stop

# Same third-reader delay in each control. Change only the pre-signal delay.
PAIRS = (350, 0, 0, 350)
RESUME = 1050


def capture(app):
    cpus = sorted(os.sched_getaffinity(0))[:2]
    signal, report = shutdown.signal, shutdown.mixed_report
    for delay in PAIRS:
        held = {}

        def send(proc, command):
            if command == "stop" and not held:
                held["enter"] = monotonic_ns()
                if delay:
                    sleep(delay / 1000)
                held["send"] = monotonic_ns()
            return signal(proc, command)

        def wait(proc, writer, received, eof, start, grace):
            report(proc, writer, received, eof, start, grace)
            if writer == 2:
                held["pause"] = monotonic_ns()
                target = round(start * SECOND) + RESUME * 1_000_000
                sleep(max(0, target - monotonic_ns()) / SECOND)
                held["release"] = monotonic_ns()

        with patch.object(shutdown, "signal", send), patch.object(shutdown, "mixed_report", wait):
            row = stop(app, *cpus, {}, True)
        affinity.emit(dict(cpus=cpus, binaries=identity(app), delay=delay, held=held, **row))


def verify(rows, pin):
    misses = []
    previous = 0
    for i, (row, delay) in enumerate(zip(rows, PAIRS, strict=True), 1):
        require(row["binaries"] == pin and row["delay"] == delay, "wrong control")
        result, gaps = replay.trial(row, rows[0]["cpus"], 0, True, None, previous, {})
        previous = row["end"]
        require(not gaps, "control had compiler activity")
        expected = "late" if delay else "partial 3"
        if result != expected:
            # Preserve the failed prediction. A passed final check can
            # precede a delayed task report, as in the first control.
            require(delay and result == "order 3" and row["third"]["passed"] == 1,
                    "unexpected control failure")
            misses.append(("offset", i, f"expected {expected}, got {result}"))
        limit = round(row["portable"]["2"]["origin"] * SECOND) + SECOND
        h = row["held"]
        ordered(row["start"], h["enter"], h["enter"] + delay * 1_000_000,
                h["send"], row["clock"]["arm"], row["lines"][1][1], h["pause"], limit,
                limit + (RESUME - 1000) * 1_000_000, h["release"], row["reads"]["3"]["resume"])
        if delay:
            ordered(h["release"], row["third"]["checked"], row["clock"]["arm"] + SECOND)
        else:
            ordered(row["clock"]["callback"], h["release"])
    return misses


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve())
