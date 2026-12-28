"""Linux placement for the matched JIT repeat. Keep the parent on CPU 4."""
from contextlib import contextmanager
import os
from pathlib import Path
from unittest.mock import patch

from bench.deployment import run as deployment

SERVER = [0, 1]
DRIVER = [2, 3]
PARENT = [4]


def prefix(cpus):
    return ["taskset", "-c", ",".join(map(str, cpus))]


def masks(pid):
    # GC threads can be pinned to just one of the two CPUs. Record the
    # union over live threads so even a single outlying CPU is visible.
    allowed = set()
    for task in Path(f"/proc/{pid}/task").iterdir():
        try:
            allowed.update(os.sched_getaffinity(int(task.name)))
        except ProcessLookupError:
            continue
    return sorted(allowed)


def snapshot(server, driver):
    stat = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
    result = dict(server_cpus=masks(server), driver_cpus=masks(driver), parent_cpus=masks("self"),
                  throttled_us=int(stat["throttled_usec"]), throttles=int(stat["nr_throttled"]))
    validate(result)
    return result


def validate(sample):
    for key, expected in (("server_cpus", SERVER), ("driver_cpus", DRIVER), ("parent_cpus", PARENT)):
        if sample[key] != expected or any(type(x) is not int for x in sample[key]):
            raise ValueError(f"unexpected {key}")
    for key in ("throttled_us", "throttles"):
        if type(sample[key]) is not int or sample[key] < 0:
            raise ValueError(f"invalid {key}")


@contextmanager
def separate():
    command = deployment.command
    original = os.sched_getaffinity(0)
    if Path("/sys/fs/cgroup/cpu.max").read_text().split() != ["400000", "100000"]:
        raise ValueError("expected a four-CPU quota")
    try:
        os.sched_setaffinity(0, PARENT)
        with patch.object(deployment, "command", lambda *args: prefix(SERVER) + command(*args)):
            yield
    finally:
        os.sched_setaffinity(0, original)


def check(rows, separate):
    # One cgroup covers all three processes. Do not assign a throttle to
    # a particular process or infer a time spent waiting per request.
    totals = dict(throttles=0, throttled_us=0)
    previous = None
    for row in rows:
        fields = ("placement_start", "placement_end")
        if not separate:
            if any(k in row for k in fields):
                raise ValueError("use --separate for pinned trials")
            continue
        if not all(k in row for k in fields):
            raise ValueError("missing placement")
        start, end = (row[k] for k in fields)
        validate(start)
        validate(end)
        for key in totals:
            if not (previous is None or previous[key] <= start[key]) or start[key] > end[key]:
                raise ValueError("throttle counters went backwards")
            totals[key] += end[key] - start[key]
        previous = end
    return totals
