"""Use the same paired GET schedule as the callback-entry experiment."""
import argparse
import csv
import os
from pathlib import Path
import sys

from ....idle_buffers.capacity.run import measure
from ..run import schedule, setting

# Preserve both controls and the order of every launch.
LABELS = {"default": "default", "repeat": "repeat", "nospin": "early", "inline": "reuse"}


def order(reverse=False):
    groups = list(schedule())
    if reverse:
        groups = [g[::-1] for g in reversed(groups)]
    for number, group in enumerate(groups, 1):
        for position, mode in enumerate(group, 1):
            yield number, position, LABELS[mode]


def run(work, reverse):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__:
        raise ValueError("requires four CPUs and assertions")
    print("client", cpus[:2], "server", cpus[2:], file=sys.stderr)
    writer = None
    for number, position, mode in order(reverse):
        print(number, position, mode, file=sys.stderr, flush=True)
        stock = mode in ("default", "repeat")
        with setting("default" if stock else "inline"):
            row = dict(round=number, position=position, mode=mode,
                       **measure(work, "stock" if stock else mode, 3, cpus))
        if writer is None:
            writer = csv.DictWriter(sys.stdout, row, lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    run(args.work.resolve(), args.reverse)
