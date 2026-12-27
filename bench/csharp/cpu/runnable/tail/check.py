"""Move two known delays to opposite ends of the final socket sweep."""
import os
from pathlib import Path
import sys

from bench.csharp.idle_buffers.input.adaptive.latency.calibrate import control
from .capture import WINDOWS, launch, setting
from .client import build_client, source
from .report import split


def check(work):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__ or "GOMAXPROCS" in os.environ:
        raise ValueError("requires four CPUs, assertions and default Go scheduling")
    # The earlier probe used one measured window, followed by phase 2.
    # Retain the two 25 ms delays but move them to the new final phase.
    go = source(control())
    if go.count("phase == 2 &&") != 2:
        raise ValueError("review the two controlled delays")
    build_client(work / "control", go.replace("phase == 2 &&", f"phase == {WINDOWS + 1} &&"))
    with setting("default"):
        peers = launch(work, cpus, 4, "control/load")
    _, width = split(peers)
    # The join sorts by local port. Each peer is visited once in the sweep.
    before = peers[0][-1][-1]
    _, _, exchange, head, reply, _, gap = peers[-1][-1]
    after = exchange - head - reply - gap - width
    print(f"Lower bounds in ms, before read {before/1e6:.3f}, after submission {after/1e6:.3f}")
    if min(before, after) < 20_000_000:
        raise ValueError("could not recover at least 20 ms of each 25 ms pause")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
