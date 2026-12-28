"""Repeat #370's fixed rotations of all-active 100 and 1,000 clients."""
import argparse
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

from bench.scale.rattle_claim_expiry import active
from bench.scale.rattle_watches import trial
from .trial import plan, prior, pins, require

ORDER = ("stock", "plain4", "Hyper", "cached8", "cached4", "plain8")


def capture(path, folder, driver, hyper, reverse):
    prior.clean()
    require(os.sched_getaffinity(0) == set(range(4)), "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime size")
    bins = dict(stock=folder/"stock", plain=folder/"plain", cached=folder/"cached",
                active=driver, Hyper=hyper)
    pins.verify(bins)
    with path.open("x") as stream:
        for n, size, arm in active.schedule(reverse):
            name, width = active.adapter(arm)
            row = dict(round=n, clients=size, arm=arm, sha256=pins.PINS[name], driver=pins.PINS["active"])
            try:
                row.update(trial.trial(bins, width, size, variant=name))
            except (OSError, RuntimeError, AssertionError, ValueError, subprocess.SubprocessError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
            print(n, size, arm, row.get("result", {}).get("status", row.get("failure")), flush=True)
    pins.verify(bins)


def read(lines, reverse=False):
    rows = list(lines)
    for line in rows:
        row = json.loads(line)
        require("failure" not in row, row.get("failure", "launch"))
    return active.read(rows, reverse)


def compare(first, last):
    print("clients arm control wins rate CPU exchange PSS")
    for size in (100, 1000):
        for width in ("4", "8"):
            for control in ("plain"+width, "stock", "Hyper"):
                wins, *values = active.ratios(first, size, "cached"+width, control, reverse=last)
                print(size, "cached"+width, control, wins, *(round(v, 4) for v in values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=3)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--reverse", action="store_true")
    options.add_argument("--combine", type=Path)
    args = parser.parse_args()
    with plan(), patch.object(active, "ORDER", ORDER):
        if args.capture:
            capture(args.path, *(p.resolve() for p in args.capture), args.reverse)
        with args.path.open() as stream:
            first = read(stream, args.reverse)
        if trial.summarize(first):
            raise SystemExit(1)
        if args.combine:
            with args.combine.open() as stream:
                last = read(stream, True)
            if trial.summarize(last):
                raise SystemExit(1)
            compare(first, last)
