"""Repeat each complete borrowed-listener lifetime in the same process."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from time import monotonic_ns, process_time_ns

from ...cold import run
from ...placement import CYCLES, WARMUPS
from ..capture import capture, observe


def order(smoke=False):
    for pos, (arm, reader) in enumerate(run.REPEAT[:6] if smoke else run.REPEAT):
        yield pos, reader, "aot" if arm == "stock" else "jit"


def cycle(proc, queued):
    counters = []
    with observe(counters):
        events = run.exchange(proc, queued)
    return events, counters


def sample(folder, point, *, queues=(1, 128), read=cycle, args=(), after_batch=None):
    _, reader, mode = point
    os.sched_setaffinity(0, run.READERS[reader])
    command = ["taskset", "-c", "0,1", folder / mode / "Cold", *args]
    client = []
    start = monotonic_ns()
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            for queued in queues:
                warmups = [read(proc, queued) for _ in range(WARMUPS)]
                before = process_time_ns()
                measured = [read(proc, queued) for _ in range(CYCLES)]
                client.append((queued, process_time_ns() - before, warmups + measured))
                if after_batch is not None:
                    after_batch(proc, queued, start)
            report = json.loads(proc.stdout.readline())
            if proc.wait(timeout=10) or proc.stdout.read():
                raise ValueError("unexpected process exit")
        finally:
            if proc.poll() is None:
                proc.kill()
    for batch, (queued, cpu, events) in zip(report["batches"], client, strict=True):
        if queued != batch["queued"]:
            raise ValueError("queue mismatch")
        batch["client"] = cpu
        batch["reader"] = []
        for t, (stamps, counters) in zip(batch["warmups"] + batch["measured"], events, strict=True):
            t.update(stamps)
            for key in t:
                if key != "calls":
                    t[key] -= start
            batch["reader"].append(counters)
    return dict(point=point, **report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    capture(args.folder.resolve(), args.smoke, schedule=order, measure=sample, timeout=180)
