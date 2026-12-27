"""Rotate three write policies and a repeat launch on the same CPU set."""
import argparse
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns
from unittest.mock import patch

from bench.scale import run as scale
from bench.scale.active.run import processes
from ..dispatch.capture import digest, schedule, trial
from .build import PIN, POLICIES

ARMS = (*POLICIES, "repeat")
# Same four-sender client. Add a reply larger than typical loopback queues.
CASES = {key: scale.CASES[key] for key in ("3 B", "64 KiB", "1 MiB")}
CASES["6 MiB"] = (6 << 20, 4, 50, 200)


def prompt(path, load, arm, n, case):
    size, connections, warm, count = CASES[case]
    port = scale.PORTS["Blood"]
    cmd = scale.command("Blood", [str(path), str(port)], None, connections)
    before = digest(path)
    begin = monotonic_ns()
    # Use the active benchmark's PPid scan on kernels without task/*/children.
    with patch.object(scale, "processes", processes):
        result = scale.measure("Blood", cmd, str(load), size, connections, warm, count)
    row = dict(arm=arm, round=n, case=case, pin=PIN, binary=before, load=digest(load),
               cpus=sorted(os.sched_getaffinity(0)), begin=begin, finish=monotonic_ns(), **result)
    if before != digest(path):
        raise RuntimeError("binary changed during trial")
    print(json.dumps(row, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux":
        sys.exit("requires Linux with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["paused", "immediate", *CASES])
    for arm in POLICIES:
        parser.add_argument(arm, type=Path)
    parser.add_argument("--load", type=Path, help="compiled bench/scale/main.go for prompt readers")
    args = parser.parse_args()
    if args.case in CASES and not args.load:
        parser.error("prompt readers require --load")
    missed = []
    for n, arm in schedule(ARMS):
        path = getattr(args, "ordinary" if arm == "repeat" else arm).resolve()
        if args.case in CASES:
            prompt(path, args.load.resolve(), arm, n, args.case)
        elif not trial(path, arm, n, args.case == "immediate"):
            missed.append((n, arm))
    if missed:
        sys.exit(f"missed strict one-second target: {missed}")
