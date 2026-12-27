"""Use fresh processes for the default watch, portable switch and early watch."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import sys
from time import monotonic_ns
from unittest.mock import patch

from ..cold import run


def order():
    for alternative in ("portable", "early"):
        for pos, (arm, reader) in enumerate(run.REPEAT):
            for queued in (1, 128):
                for trial in range(run.TRIALS):
                    yield alternative, pos, reader, alternative if arm == "stock" else "default", queued, trial


def sample(point, hashes):
    _, pos, reader, mode, queued, trial = point
    counters = []
    response = run.response

    def read(peer):
        if counters:
            return response(peer)
        before = monotonic_ns()
        stats = Path("/proc/thread-self/schedstat")
        cpu, wait, _ = map(int, stats.read_text().split())
        stamp = response(peer)
        end_cpu, end_wait, _ = map(int, stats.read_text().split())
        counters.extend((end_cpu - cpu, end_wait - wait, monotonic_ns() - before))
        return stamp

    with patch.object(run, "response", read), patch.dict(os.environ, FRONT_WATCH=mode):
        row = run.trial((pos, reader, "direct", queued, trial), hashes)
    row["point"] = point
    return dict(reader=counters, **row)


def capture(folder, smoke):
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        raise ValueError("set DOTNET_PROCESSOR_COUNT=2")
    run.BIN = folder
    affinity = os.sched_getaffinity(0)
    if not set(run.SERVER + run.READERS["separate"]) <= affinity:
        raise ValueError("need CPUs 0 to 3")
    files = ("Cold.dll", "Http11.dll")

    def identity():
        return {name: sha256((folder / name).read_bytes()).hexdigest() for name in files}

    hashes = identity()
    previous = signal.signal(signal.SIGALRM, run.timeout)
    try:
        for point in order():
            if smoke and (point[1] not in (0, 1, 3, 4) or point[-1]):
                continue
            if not point[-1]:
                print(point, file=sys.stderr, flush=True)
            signal.alarm(60)
            row = sample(point, hashes)
            signal.alarm(0)
            if identity() != hashes:
                raise ValueError("changed host")
            print(json.dumps(row, separators=(",", ":")), flush=True)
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
