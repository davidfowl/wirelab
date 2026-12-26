"""Measure successful fixed-length producer writes without queue test hooks."""
import argparse
import csv
from pathlib import Path
import os
import sys

from .....idle_buffers.capacity.run import measure, SIZES
from ...run import schedule, setting


def order():
    labels = {"default": "default", "repeat": "repeat", "inline": "both", "nospin": "success"}
    for number, modes in enumerate(schedule(), 1):
        for size in SIZES if number % 2 else reversed(SIZES):
            for position, mode in enumerate(modes, 1):
                yield number, size, position, labels[mode]


def run(work):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__:
        raise ValueError("requires four CPUs and assertions")
    print("client", cpus[:2], "server", cpus[2:], file=sys.stderr)
    writer = None
    for number, size, position, mode in order():
        print(number, size, position, mode, file=sys.stderr, flush=True)
        stock = mode in ("default", "repeat")
        with setting("default" if stock else "inline"):
            row = dict(round=number, size=size, position=position, mode=mode,
                       **measure(work, "stock" if stock else mode, size, cpus))
        if writer is None:
            writer = csv.DictWriter(sys.stdout, row, lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    run(parser.parse_args().work.resolve())
