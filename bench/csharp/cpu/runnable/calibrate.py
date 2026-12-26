"""Check that Linux schedstat distinguishes running from waiting for one CPU."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

# Bound the worker lifetime even if the controller disappears.
SPIN = """
import os, sys, time
os.sched_setaffinity(0, {int(sys.argv[1])})
print("ready", flush=True)
end = time.monotonic() + 5
while time.monotonic() < end:
    pass
"""


def snapshot(worker):
    path = Path(f"/proc/{worker.pid}/task/{worker.pid}/schedstat")
    cpu, wait, slices = map(int, path.read_bytes().split())
    if worker.poll() is not None:
        raise RuntimeError("worker exited during calibration")
    return cpu, wait, slices


def sample(cpu, count):
    with ExitStack() as stack:
        workers = []
        for _ in range(count):
            worker = stack.enter_context(subprocess.Popen(
                [sys.executable, "-B", "-c", SPIN, str(cpu)], stdout=subprocess.PIPE))
            stack.callback(worker.kill)  # Popen then closes the pipe and reaps the child.
            if not select.select([worker.stdout], [], [], 2)[0] or worker.stdout.readline() != b"ready\n":
                raise RuntimeError("worker failed to start")
            if os.sched_getaffinity(worker.pid) != {cpu}:
                raise RuntimeError("worker affinity changed")
            workers.append(worker)
        start = time.monotonic_ns()
        before = [snapshot(w) for w in workers]
        time.sleep(0.4)
        after = [snapshot(w) for w in workers]
        wall = time.monotonic_ns() - start
    tasks = []
    for first, last in zip(before, after, strict=True):
        run, wait, slices = (b - a for a, b in zip(first, last, strict=True))
        if run <= 0 or wait < 0 or slices < 0:
            raise RuntimeError("invalid schedstat deltas")
        tasks.append(dict(run_ns=run, wait_ns=wait, slices=slices))
    return dict(wall_ns=wall, tasks=tasks)


def main():
    cpu = min(os.sched_getaffinity(0))
    solo = sample(cpu, 1)
    pair = sample(cpu, 2)
    # Require a clear independent wait signal for each competitor. A solo
    # worker may run the whole interval without another context switch.
    baseline = solo["tasks"][0]["wait_ns"] / solo["wall_ns"]
    passed = all(t["slices"] > 0 and t["wait_ns"] / pair["wall_ns"] >= baseline + 0.10
                 for t in pair["tasks"])
    print(json.dumps(dict(solo=solo, pair=pair, passed=passed)))
    if not passed:
        raise SystemExit("same-CPU contention did not clearly increase runnable wait")


if __name__ == "__main__":
    main()
