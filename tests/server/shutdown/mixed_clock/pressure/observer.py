"""Force the observer past grace only after sampling the third writer's pipe."""
from argparse import ArgumentParser
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import patch

from ..replay import SECOND, ordered, require
from ..runtime_async.replay import LATE_READS, bounds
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


def visibility(row):
    """Specialize the existing first-byte theorem to the actual ioctl brackets."""
    points = [*row["points"]["3"], row["reports"]["3"]]
    lo, hi = bounds(points)
    if lo is None or hi is None:
        return "unbounded"
    origin = round(row["portable"]["2"]["origin"] * SECOND)
    samples = []
    for p in points:
        values = (p["before"][0], p["checked"], p["pending"])
        require(all(type(n) is int and n >= 0 for n in values), "invalid pipe probe")
        samples.append("⟨%d,%d,%d⟩" % values)
    source = Path(__file__).parents[1] / "runtime_async/Visibility.lean"
    proof = source.read_text() + f"""
open Visibility
def probes : List Snapshot := [{",".join(samples)}]
example (arrival : Nat) (valid : ∀ s ∈ probes, agrees arrival s) :
    {lo} < arrival ∧ arrival ≤ {hi} := by
  have h := bounds probes arrival valid
  exact ⟨h.1 _ (by decide), h.2 _ (by decide)⟩
"""
    subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], input=proof,
                   text=True, check=True, timeout=60)
    print("reader 3 first pipe byte, ns after stop (lower, upper]", lo-origin, hi-origin)
    if lo >= origin + SECOND:
        return "after"
    if hi < origin + SECOND:
        return "before"
    return "uncertain"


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
