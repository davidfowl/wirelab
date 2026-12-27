"""Force the observer past grace only after sampling the third writer's pipe."""
from argparse import ArgumentParser
import os
from pathlib import Path
import time
from unittest.mock import patch

from ..replay import SECOND, ordered, require
from ..runtime_async.replay import LATE_READS
from ..runtime_async.report import replay
from ..runtime_async.report.capture import affinity, identity, shutdown, stop


def check(row, pin):
    require(row["binaries"] == pin, "different host")
    result, gaps = replay.trial(row, row["cpus"], 0, False, None, 0, {})
    require(result == LATE_READS and not gaps, "expected the original grace failure")
    third = row["reports"]["3"]
    limit = round(row["portable"]["2"]["origin"] * SECOND) + SECOND
    require(third["pending"] == len(b"written 3\n") and third["checked"] < limit,
            "no complete line before grace")
    enter, wake = row["pause"]
    ordered(third["checked"], enter, limit, wake, third["after"][0])
    require(wake - enter >= SECOND, "short observer pause")


def capture(app):
    cpus = sorted(os.sched_getaffinity(0))[:2]
    require(len(cpus) == 2, "need distinct CPUs")
    control = shutdown.control_line
    pause = []

    def delay(proc, expected, **kwargs):
        # affinity.stop has already sampled FIONREAD. Leave the server
        # running while only the client waits before consuming the line.
        if expected == "written 3":
            pause.append(time.monotonic_ns())
            time.sleep(1)
            pause.append(time.monotonic_ns())
        return control(proc, expected, **kwargs)

    pin = identity(app)
    with patch.object(shutdown, "control_line", delay):
        row = stop(app, *cpus, {}, False)
    row.update(pause=pause, binaries=pin, cpus=cpus)
    affinity.emit(row)
    check(row, identity(app))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use DOTNET_PROCESSOR_COUNT=2")
    capture(parser.parse_args().app.resolve())
