"""Replay the first-read experiment at absolute wave targets on separate CPUs."""
from collections import Counter
import os
from pathlib import Path
import sys

from .. import run
from . import clocks

SERVER = {0, 1, 2, 3}
DRIVER = {4}


def command(cmd):
    return ["taskset", "-c", "4", "env", f"WIRELAB_PERIOD={clocks.INTERVAL_NS}ns", "GOMAXPROCS=1", *cmd]


def throttling():
    values = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
    return Counter({key: int(values[key]) for key in ("nr_periods", "nr_throttled", "throttled_usec")})


def check_affinity(hosts, client, binary):
    for pid in (*hosts, client):
        expected = DRIVER if pid == client else SERVER
        if os.sched_getaffinity(pid) != expected:
            raise ValueError("unexpected process affinity")
        for path in Path(f"/proc/{pid}/task").iterdir():
            try:
                cpus = os.sched_getaffinity(int(path.name))
            except ProcessLookupError:
                continue  # A transient worker exited during enumeration.
            if not cpus <= expected:
                raise ValueError("thread outside its CPU set")
    if not Path(f"/proc/{client}/exe").samefile(binary):
        raise ValueError("unexpected client")


def summarize(trace, size, waves, delta):
    return dict(server_cpus=sorted(SERVER), driver_cpus=sorted(DRIVER), interval_ns=clocks.INTERVAL_NS,
                cgroup=dict(delta), **clocks.summarize(trace, size, waves))


if __name__ == "__main__":
    if os.sched_getaffinity(0) != SERVER:
        raise SystemExit("start with taskset -c 0-3 and leave CPU 4 available to the client")
    run.capture(Path(sys.argv[1]).resolve(), sys.argv[2], pacing=sys.modules[__name__])
