"""Check whether end-of-run memory remains after the four clients exit."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic_ns, sleep

from ..dispatch.capture import pss
from .run import ARMS, CASES, PIN, POLICIES, digest, scale, schedule


def observe(path, load, arm, n):
    size, connections, warm, count = CASES["6 MiB"]
    port = scale.PORTS["Blood"]
    cmd = scale.command("Blood", [str(path), str(port)], None, connections)
    row = dict(pin=PIN, binary=digest(path), load=digest(load), arm=arm, round=n,
               cpus=sorted(os.sched_getaffinity(0)), begin=monotonic_ns())
    with scale.server(cmd, port) as proc:
        scale.store(port, bytes(range(256)) * (size // 256))
        row["idle_kib"] = pss(proc.pid)
        for wave in (1, 2):
            args = (port, scale.PATH, size, connections, scale.SENDERS, warm, count)
            client = subprocess.run([load, *map(str, args)], input="go\n", text=True,
                                    stdout=subprocess.PIPE, check=True, timeout=60)
            ended = monotonic_ns()
            ready, result = client.stdout.splitlines()
            assert ready == "ready" and int(result.split(",")[0]) == count
            closed = pss(proc.pid)
            sleep(1)
            sampled = monotonic_ns()
            row[f"wave{wave}"] = dict(requests=count, ended=ended, sampled=sampled,
                                       closed_kib=closed, quiet_kib=pss(proc.pid))
        if proc.poll() is not None:
            raise RuntimeError("server exited")
    if row["binary"] != digest(path):
        raise RuntimeError("binary changed")
    print(json.dumps(dict(row, finish=monotonic_ns()), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux":
        sys.exit("requires Linux with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    for arm in POLICIES:
        parser.add_argument(arm, type=Path)
    parser.add_argument("--load", type=Path, required=True)
    args = parser.parse_args()
    for n, arm in schedule(ARMS):
        binary = getattr(args, "ordinary" if arm == "repeat" else arm)
        observe(binary.resolve(), args.load.resolve(), arm, n)
