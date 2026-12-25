"""Run an observer and its children on one CPU, optionally with one more runnable task."""
from contextlib import contextmanager
import os
import subprocess
import sys


def pairs(count):
    """Alternate which trial runs first. Each adapter inherits our CPU affinity."""
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    for pair in range(1, count + 1):
        for busy in ((False, True) if pair % 2 else (True, False)):
            yield cpu, pair, busy


@contextmanager
def competition(enabled):
    if not enabled:
        yield
        return
    # Inherit the same CPU as the adapter and its observer, for at most 30 s.
    code = """
import time
end = time.monotonic() + 30
print('ready', flush=True)
while time.monotonic() < end:
    pass
"""
    with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE) as worker:
        try:
            if worker.stdout.readline() != b"ready\n":
                raise RuntimeError("competitor failed to start")
            yield
            if worker.poll() is not None:
                raise RuntimeError("competitor exited during trial")
        finally:
            worker.terminate()
