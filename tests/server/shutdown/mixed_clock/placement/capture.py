"""Move the two ends of the same .NET stop across a fixed compiler workload."""
import argparse
from contextlib import contextmanager
import hashlib
from itertools import groupby
import json
import os
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from ..build_load import measure, shutdown
from ..contended import builder
from ..probe import build
from ..writer_two import live_compilers, progress

JOBS = 16


@contextmanager
def workload(work, count, cpu):
    original = os.sched_getaffinity(0)
    jobs = {}
    try:
        os.sched_setaffinity(0, {cpu})
        for i in range(count):
            jobs[str(i)] = builder(work, i, watch=True)
        if jobs:
            time.sleep(2)
        yield jobs
    finally:
        os.sched_setaffinity(0, original)
        for job in jobs.values():
            try:
                os.killpg(job.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for job in jobs.values():
            job.wait(timeout=30)


def stop(app, client, server, jobs, home):
    # The traced probe's restart inherits the same taskset prefix.
    child, pause = shutdown.child, shutdown.pause
    observed = {}

    def pinned(command, port, **kwargs):
        return child(["taskset", "-c", str(server), *command], port, **kwargs)

    def barrier(proc, sock, reader, phase, index):
        pause(proc, sock, reader, phase, index)
        if index == 3:
            observed.update(client=sorted(os.sched_getaffinity(0)),
                            server=sorted(os.sched_getaffinity(proc.pid)))
            if observed != dict(client=[client], server=[server]):
                raise ValueError("placement changed before stop")

    os.sched_setaffinity(0, {client})
    before = live_compilers(jobs, home)
    with patch.object(shutdown, "child", pinned), patch.object(shutdown, "pause", barrier):
        row = measure(app, True, jobs, detail=True)
    ticks = progress(before, live_compilers(jobs, home))
    return dict(affinity=observed, compiler_ticks=ticks, traced=True, **row)


def plan():
    # Mirror the loaded CPU, swap first position on each pair, and keep
    # controls on both sides of each episode. No retry or induced delay.
    for cpu in (0, 1):
        for phase, pairs in (("before", 1), ("during", 4), ("after", 1)):
            for pair in range(pairs):
                for position in (0, 1):
                    client = (pair + position) % 2
                    yield cpu, phase, pair, client, 1 - client


def run(app, root, cpus, separate):
    digest = hashlib.sha256(app.read_bytes()).hexdigest()
    for (slot, phase), group in groupby(plan(), lambda entry: entry[:2]):
        count = JOBS if phase == "during" else 0
        load_cpu = separate if separate is not None else cpus[slot]
        with TemporaryDirectory(dir=root) as home, workload(Path(home), count, load_cpu) as jobs:
            for _, _, pair, client, server in group:
                row = stop(app, cpus[client], cpus[server], jobs, home)
                data = dict(cpus=cpus, slot=slot, phase=phase, pair=pair, sha256=digest, **row)
                if separate is not None:
                    data["separate"] = separate
                print(json.dumps(data, separators=(",", ":")), flush=True)
                print(slot, phase, pair, client, row["verdict"].get("error", "pass"), file=sys.stderr)
                yield "error" not in row["verdict"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, help="reuse the traced Checks.dll for a repeat")
    parser.add_argument("--separate", action="store_true", help="pin compiler loops to a third CPU")
    args = parser.parse_args()
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus) < 2 + int(args.separate) or os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use two CPUs (three for --separate) and DOTNET_PROCESSOR_COUNT=2")
    with TemporaryDirectory() as work:
        results = list(run(args.probe or build(Path(work)), Path(work), cpus[:2], cpus[2] if args.separate else None))
    raise SystemExit(int(not all(results)))
