"""Vary only request field count and position over the #435 checked driver."""
import argparse
from itertools import permutations
import json
import os
from pathlib import Path

from bench.deployment.footprint.board.check import replacement
from bench.deployment.footprint.run import PORT, child, port_lock, ready
from examples.apps.check import board, jobs
from ..first.run import command, conditional_first, digest, measure

ARMS = ("stock", "indexed", "array")
MIXES = (("mixed", "short"), ("mixed", "medium"), ("mixed", "late"),
         ("revalidate", "early"), ("revalidate", "late"))


def schedule():
    arms = (*ARMS, "repeat")  # repeat runs the same indexed binary
    orders = [tuple(arms[(i + j) % 4] for j in (0, 1, 3, 2)) for i in range(4)]
    first = [(i, name, layout, "ordinary", arm) for i, order in enumerate(orders, 1)
             for name, layout in (MIXES if i % 2 else reversed(MIXES)) for arm in order]
    yield from first
    for i, name, layout, mode, arm in reversed(first):
        yield 9 - i, name, layout, mode, arm
    for i, order in enumerate(permutations(ARMS), 1):
        for name, layout in MIXES if i % 2 else reversed(MIXES):
            for arm in order:
                yield i, name, layout, "probe", arm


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
    for batch, name, layout, mode, arm in schedule():
        if args.check and (batch != 1 or layout != "late" or arm == "repeat"):
            continue
        os.environ["BOARD_LAYOUT"] = layout
        row = measure(args.root, batch, name, mode, arm)
        print(json.dumps(dict(row, layout=layout), separators=(",", ":")), flush=True)
