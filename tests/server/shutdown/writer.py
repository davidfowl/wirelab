"""Locate delays in the Linux .NET shutdown.write.expire schedule (#128)."""
import argparse
from functools import partial
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory, TemporaryFile
import time
from unittest.mock import patch

from tests.server.shutdown.probe import ROOT, build

sys.path.insert(0, str(ROOT / "conformance"))
import shutdown

LATE = "shutdown exceeded grace and scheduling allowance"


def timeline(line, observations):
    if not line.startswith("stop128 "):
        raise ValueError(f"missing adapter trace: {line}")
    trace = {key: int(value) for key, value in (pair.split("=") for pair in line.split()[1:])}
    # Linux .NET and Python both sample CLOCK_MONOTONIC. Verify the units
    # and that every server timestamp fits between these two client stamps.
    if trace.pop("frequency") != 1_000_000_000:
        raise ValueError("expected .NET nanosecond timestamps")
    grace = trace.pop("grace")
    trace.update(observations)
    start = trace.pop("sent")
    if not all(start <= t <= trace["observed"] for t in trace.values()):
        raise ValueError(f"missing stage or incompatible clocks: {trace}, sent={start}")
    times = {name: round((t - start) / 1e6, 3) for name, t in trace.items()}
    return dict(grace_ms=grace, limit_ms=grace + shutdown.STOP_SLACK * 1000,
                due_ms=[round(times[key] + grace, 3) for key in ("arm", "armed")], ms=times)


def trial(app, delay_ms):
    marks = {}
    signal, control_line = shutdown.signal, shutdown.control_line

    def send(proc, command):
        if command == "stop":
            marks.setdefault("sent", time.monotonic_ns())
        signal(proc, command)

    def read(proc, expected):
        line = control_line(proc, expected)
        if expected == "draining":
            marks["draining"] = time.monotonic_ns()
        elif expected == "stopped TimedOut 0":
            marks["observed"] = time.monotonic_ns()
        return line

    # Keep the portable oracle, including its own start and end timestamps,
    # truncated-prefix check, successor count and unmodified scheduling slack.
    with TemporaryFile(mode="w+") as log, \
            patch.object(shutdown, "child", partial(shutdown.child, stderr=log)), \
            patch.object(shutdown, "signal", send), patch.object(shutdown, "control_line", read):
        try:
            report = shutdown.schedule(["dotnet", str(app), str(delay_ms)], "write", True)
        except TimeoutError as error:
            if not str(error).startswith(LATE):
                raise
            report = {"error": str(error)}
        log.seek(0)
        stamps = timeline(log.read().strip(), marks)
    return dict(delay_ms=delay_ms, **stamps, portable=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs < 1 or sys.platform != "linux" or not __debug__:
        parser.error("use Linux, assertions enabled, and at least one normal run")
    missed = False
    with TemporaryDirectory() as tmp:
        app = build(Path(tmp))
        for _ in range(args.runs):
            row = trial(app, 0)
            print(json.dumps(row), flush=True)
            missed |= "error" in row["portable"]
        # Delay the report only after the adapter has verified the writer.
        control = trial(app, int(shutdown.STOP_SLACK * 1000) + 200)
        print(json.dumps(control), flush=True)
        times, limit = control["ms"], control["limit_ms"]
        if "error" not in control["portable"] or not times["ready"] < limit < times["reporting"]:
            raise RuntimeError("control did not isolate a late stop report")
    raise SystemExit(int(missed))


if __name__ == "__main__":
    main()
