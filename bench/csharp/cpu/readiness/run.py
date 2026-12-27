"""Compare each callback placement in a fresh, two-CPU server process."""
from itertools import product
import os
from pathlib import Path
import subprocess
import sys

from ...threadpool.latency.run import setting

POOLS = ("default", "limited")
MODES = ("sync", "async", "dedicated")
OBSERVERS = ("observe", "blind")
FIELDS = ("round,pool,mode,observer,window_ms,max_workers,ready_ns,resume_ns,handler_ns,"
          "verified_ns,release_ns,completed").split(",")


def order():
    trials = list(product(POOLS, MODES, OBSERVERS))
    for number, window in enumerate((500, 500, 500, 500, 2000), 1):
        for pool, mode, observer in trials:
            yield number, pool, mode, observer, window
        trials.reverse()
        if number % 2 == 0:
            trials = trials[5:] + trials[:5]


def capture(tree):
    if len(os.sched_getaffinity(0)) != 2:
        raise ValueError("pin the process to two CPUs")
    print(",".join(FIELDS))
    with setting("default"):
        for key in order():
            print(*key, file=sys.stderr, flush=True)
            cmd = ["dotnet", tree / "publish/Probe.dll", *map(str, key[1:])]
            reply = subprocess.check_output(cmd, text=True, timeout=25)
            print(",".join(map(str, key)), reply.strip(), sep=",", flush=True)


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve())
