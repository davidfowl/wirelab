"""Measure the same connection workload with two orders of reuse and restoration."""
import argparse
from pathlib import Path
import json
import os
import sys

from ..run import CYCLES, ORDER, WINDOW, launch, require


def schedule():
    for i, name in enumerate(ORDER):
        # Reverse both the server and the restoration order across blocks.
        for first in ((False, True) if i % 2 == 0 else (True, False)):
            yield i // 2, name, first


def pairs():
    # One cycle per launch. For each pause duration, compare both
    # listeners directly and swap which one starts the next pair.
    for cycle in range(CYCLES):
        for first in (False, True):
            for policy in (ORDER[:2] if (cycle + first) % 2 == 0 else ORDER[2:]):
                yield cycle, policy, first


def main(work, short):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and pin CPUs 0,1")
    failed = False
    for block, name, first in pairs() if short else schedule():
        binary = work / name / "examples/blood/probe"
        cycles = (block,) if short else range(CYCLES)
        row = launch(binary, name, block, True, phases=True, restore_first=first, cycles=cycles)
        row.update(restore_first=first)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        for wave in row["waves"]:
            failed |= len(wave["closed"]) > len(wave["stamps"])
            failed |= any(t - b >= WINDOW for b, _, t in wave["stamps"])
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--short", action="store_true")
    args = parser.parse_args()
    sys.exit(main(args.work.resolve(), args.short))
