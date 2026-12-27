"""Two waves on one pinned store, changing only the server's malloc settings."""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic_ns, sleep

from ..quiet import pss
from ..run import CASES, PIN, POLICIES, digest, scale, schedule

SETTINGS = {
    "default": {},
    "one": {"MALLOC_ARENA_MAX": "1"},
    "fixed": {"MALLOC_MMAP_THRESHOLD_": "131072"},
    "repeat": {},
}


def wave(pid, port, load, case):
    size, connections, warm, count = CASES[case]
    args = (port, scale.PATH, size, connections, scale.SENDERS, warm, count)
    clock = scale.process_clock(pid)
    with subprocess.Popen([load, *map(str, args)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as client:
        if client.stdout.readline() != "ready\n":
            raise RuntimeError("client failed warmup")
        start = clock()
        client.stdin.write("go\n")
        client.stdin.flush()
        line = client.stdout.readline()
        cpu = clock() - start
        client.stdin.close()
        if client.wait(scale.TIMEOUT):
            raise RuntimeError("client failed")
    ended = monotonic_ns()
    n, wall, p50, p99, dials = line.split(",")
    if int(n) != count:
        raise RuntimeError("incomplete wave")
    closed = pss(pid)
    sleep(1)
    return dict(requests=count, cpu_ns=cpu, wall_ns=int(wall), p50_us=float(p50),
                p99_us=float(p99), dials=int(dials), ended=ended, closed_kib=closed,
                sampled=monotonic_ns(), quiet_kib=pss(pid))


def observe(path, load, policy, case, arm, n, trace=None):
    size, connections, _, _ = CASES[case]
    port = scale.PORTS["Blood"]
    cmd = scale.command("Blood", [str(path), str(port)], None, connections)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("MALLOC_") and k != "GLIBC_TUNABLES"}
    row = dict(pin=PIN, binary=digest(path), load=digest(load), policy=policy,
               case=case, arm=arm, round=n, settings=SETTINGS[arm],
               libc=os.confstr("CS_GNU_LIBC_VERSION"),
               cpus=sorted(os.sched_getaffinity(0)), begin=monotonic_ns())
    with TemporaryFile() if trace else nullcontext() as log:
        with scale.server(cmd, port, env=env | SETTINGS[arm], stderr=log) as proc:
            scale.store(port, (bytes(range(256)) * (size // 256 + 1))[:size])
            row["idle_kib"] = pss(proc.pid)
            for i in (1, 2):
                row[f"wave{i}"] = wave(proc.pid, port, load, case)
                if trace:
                    row[f"wave{i}"]["trace"] = trace(log, port)
            if proc.poll() is not None:
                raise RuntimeError("server exited")
    if row["binary"] != digest(path) or row["load"] != digest(load):
        raise RuntimeError("binary changed")
    print(json.dumps(dict(row, finish=monotonic_ns()), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux":
        sys.exit("requires Linux with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy", choices=POLICIES)
    parser.add_argument("path", type=Path)
    parser.add_argument("load", type=Path)
    parser.add_argument("case", choices=("3 B", "6 MiB"))
    args = parser.parse_args()
    for n, arm in schedule(tuple(SETTINGS)):
        observe(args.path.resolve(), args.load.resolve(), args.policy, args.case, arm, n)
