"""Queue identical clients for JIT and Native AOT apphosts."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

from ..cold import run

FILES = ("jit/Cold", "jit/Cold.dll", "jit/Cold.runtimeconfig.json", "jit/Cold.deps.json",
         "jit/Http11.dll", "aot/Cold")


def order(smoke=False):
    for pos, (arm, reader) in enumerate(run.REPEAT):
        if smoke and pos not in (0, 1, 3, 4):
            continue
        for count in (1, 128):
            for trial in range(1 if smoke else run.TRIALS):
                yield pos, reader, "aot" if arm == "stock" else "jit", count, trial


def observe(counters):
    response = run.response

    def read(peer):
        if counters:
            return response(peer)
        stats = Path("/proc/thread-self/schedstat")
        before = monotonic_ns()
        cpu, wait, _ = map(int, stats.read_text().split())
        stamp = response(peer)
        end_cpu, end_wait, _ = map(int, stats.read_text().split())
        counters.extend((end_cpu - cpu, end_wait - wait, monotonic_ns() - before))
        return stamp

    return patch.object(run, "response", read)


def sample(folder, point):
    _, reader, mode, count, _ = point
    os.sched_setaffinity(0, run.READERS[reader])
    counters = []
    command = ["taskset", "-c", "0,1", folder / mode / "Cold", "direct", str(count)]
    with observe(counters):
        client = process_time_ns()
        start = monotonic_ns()
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                events = run.exchange(proc, count)
                client = process_time_ns() - client
                report = json.loads(proc.stdout.readline())
                if proc.wait(timeout=10) or proc.stdout.read():
                    raise ValueError("unexpected process exit")
            finally:
                if proc.poll() is None:
                    proc.kill()
    report["target"].update(events)
    report["target"] = {k: v if k == "calls" else v - start for k, v in report["target"].items()}
    return dict(point=point, reader=counters, client=client, **report)


def capture(folder, smoke, *, schedule=order, measure=sample, timeout=60, files=FILES):
    affinity = os.sched_getaffinity(0)
    if not set(run.SERVER + run.READERS["separate"]) <= affinity:
        raise ValueError("need CPUs 0 to 3")
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        raise ValueError("set DOTNET_PROCESSOR_COUNT=2")

    def identity():
        hashes = {}
        for name in files:
            with (folder / name).open("rb") as stream:
                hashes[name] = file_digest(stream, "sha256").hexdigest()
        return hashes

    hashes = identity()
    previous = signal.signal(signal.SIGALRM, run.timeout)
    try:
        for point in schedule(smoke):
            if len(point) == 3 or not point[-1]:
                print(point, file=sys.stderr, flush=True)
            signal.alarm(timeout)
            row = measure(folder, point)
            signal.alarm(0)
            if hashes != identity():
                raise ValueError("changed apphost")
            print(json.dumps(dict(row, hashes=hashes), separators=(",", ":")), flush=True)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
        os.sched_setaffinity(0, affinity)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    capture(args.folder.resolve(), args.smoke)
