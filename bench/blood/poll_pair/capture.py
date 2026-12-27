"""Pause the fixture listener across two sends, then verify co-collection from its trace."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import sys
from time import monotonic_ns, sleep
from unittest.mock import patch

from ..drain_events.capture import observed, prior, require, serial, writers
from ..drain_budget.capture import order
from .build import CANDIDATE, CONTROL, LEAD

MS = 1000000


def schedule(reverse):
    plan = []
    for suffix, pause in (("", False), ("", True), ("_trace", True), ("_one_trace", True), ("_all_trace", True)):
        for arm, phase in order(False):
            old = CONTROL if suffix else LEAD
            plan.append(((old if arm == "ack" else CANDIDATE)+suffix, phase, pause))
    return plan[::-1] if reverse else plan


def interrupt(pid, origin):
    def wait(target):
        sleep(max(0, (origin+target*MS-monotonic_ns())/1e9))

    wait(90)
    asked = monotonic_ns()
    os.kill(pid, signal.SIGSTOP)
    try:
        while os.waitid(os.P_PID, pid, os.WSTOPPED | os.WNOHANG) is None:
            require(monotonic_ns()-asked < 200*MS, "listener did not stop")
            sleep(.0001)
        stopped = monotonic_ns()
        wait(138)
        resumed = monotonic_ns()
    finally:
        os.kill(pid, signal.SIGCONT)
    return [t-origin for t in (asked, stopped, resumed, monotonic_ns())]


def sample(folder, arm, phase, pause):
    traced = arm.endswith("_trace")
    trial = observed if traced else writers.trial
    if not pause:
        return trial(folder, arm, phase)
    host = prior if traced else writers
    listen = host.listener
    exercise = writers.exercise
    offsets = []

    @contextmanager
    def fixture(*args, **kwargs):
        with listen(*args, **kwargs) as (proc, port):
            def controlled(*params):
                clock = writers.now
                task = None

                def measure():
                    nonlocal task
                    stamp = clock()
                    if task is None:
                        task = pool.submit(interrupt, proc.pid, stamp)
                    return stamp

                with ThreadPoolExecutor(max_workers=1) as pool, patch.object(writers, "now", measure):
                    result = exercise(*params)
                    offsets.extend(task.result())
                return result

            with patch.object(writers, "exercise", controlled):
                yield proc, port

    with patch.object(host, "listener", fixture):
        row = trial(folder, arm, phase)
    require(len(offsets) == 4, "missing stop sample")
    return dict(row, pause=offsets)


def capture(folder, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "assertions, CPUs 0,1")
    if mode not in ("events", "backwards", "pilot", "ordinary"):
        with patch.object(serial, "ARM", CANDIDATE):
            return serial.capture(folder, mode)
    failed = False
    plan = schedule(mode == "backwards")
    if mode == "pilot":
        plan = plan[8:10]
    elif mode == "ordinary":
        plan = plan[:8]
    for case in plan:
        row = sample(folder, *case)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not writers.check(row)
    return int(failed)


if __name__ == "__main__":
    sys.exit(capture(Path(sys.argv[1]).resolve(), sys.argv[2]))
