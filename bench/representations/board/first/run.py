"""Compare header indexing and lazy per-status replies in fresh Native AOT processes."""
import argparse
from itertools import permutations
import json
import os
from pathlib import Path

from bench.deployment.footprint.board.check import replacement
from bench.deployment.footprint.run import PORT, child, counters, line, port_lock, ready, sample, check
from bench.library import process_clock
from examples.apps.check import board, jobs
from ..run import CASES as ORIGINAL, digest, pages, signal
from .check import check as conditional_first

CASES = {**ORIGINAL, "revalidate": {"PUT": 400, "304": 3200}}
ARMS = ("stock", "indexed", "lazy")


def schedule():
    # In each block of four every arm occupies every position once and
    # every directed pair occurs once as neighbors. Reverse for the repeat.
    arms = (*ARMS, "repeat")
    orders = [tuple(arms[(i + j) % 4] for j in (0, 1, 3, 2)) for i in range(4)]
    first = [(i, name, "ordinary", arm) for i, order in enumerate(orders, 1)
             for name in (CASES if i % 2 else reversed(CASES)) for arm in order]
    yield from first
    for i, name, mode, arm in reversed(first):
        yield 9 - i, name, mode, arm
    for i, order in enumerate(permutations(ARMS), 1):
        for name in CASES if i % 2 else reversed(CASES):
            for arm in order:
                yield i, name, "probe", arm


def variant(arm):
    return "indexed" if arm == "repeat" else arm


def command(root, mode, arm):
    return [root / f"{variant(arm)}-{mode}/app/Apps", str(PORT), "16"]


def preflight(root):
    library = digest(root / "stock-ordinary/Http11.dll")
    for mode in ("ordinary", "probe"):
        for arm in ARMS:
            cmd = command(root, mode, arm)
            if digest(cmd[0].parents[1] / "Http11.dll") != library:
                raise ValueError("library changed")
            with port_lock(PORT), child(cmd) as proc:
                ready(proc)
                board(PORT)
                replacement(PORT)
                jobs(PORT)
                conditional_first(PORT)
                if proc.poll() is not None:
                    raise RuntimeError("server exited during checks")


def measure(root, batch, name, mode, arm):
    cmd = command(root, mode, arm)
    client = root / "client"
    row = dict(batch=batch, case=name, mode=mode, arm=arm, build=digest(cmd[0]), client=digest(client))
    with port_lock(PORT), child(cmd) as proc:
        ready(proc)
        clock = process_clock(proc.pid)
        with child(["taskset", "-c", "4", client, str(PORT), name]) as peer:
            if line(peer) != "ready":
                raise ValueError("warmup")
            if mode == "probe":
                row["warm"] = counters(proc, "sample")
            start = clock()
            signal(peer, "go")
            if line(peer) != "done":
                raise ValueError("measurement")
            elapsed = clock() - start
            if mode == "probe":
                row["held"] = counters(proc, "sample")
                # The final nine GETs would fill previously unused 200 slots.
                row["collected"] = counters(proc, "collect")
            else:
                row.update(cpuNs=elapsed, held=pages(proc))
            check(sample(proc.pid, PORT), 1)
            signal(peer, "check")
            stats = json.loads(line(peer))
            if peer.wait(timeout=10) or stats["Counts"] != CASES[name]:
                raise ValueError("request counts")
            row["counts"] = stats.pop("Counts")
            if mode == "ordinary":
                row.update(stats)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not __debug__ or os.sched_getaffinity(0) != set(range(4)) or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("enable assertions, use CPUs 0-3 and four .NET processors")
    if any(key.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for key in os.environ):
        raise ValueError("unset collector overrides")
    preflight(args.root)
    for trial in schedule():
        if args.check and (trial[0] != 1 or trial[1] != "revalidate" or trial[3] == "repeat"):
            continue
        print(json.dumps(measure(args.root, *trial), separators=(",", ":")), flush=True)
