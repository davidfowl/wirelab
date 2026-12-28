"""Rotate helper, no helper, two-room alternative and the two references."""
import argparse
from contextlib import contextmanager
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import subprocess
from unittest.mock import patch

from bench.scale.rattle_active_skew import load, report, trial
from bench.scale.rattle_claim_expiry.pins import PINS, require, verify
from bench.scale.rattle_watches.trial import metrics
from .admission import pinned

# Keep #373's order and substitute the 4-room helper for the 8-room pair.
ORDER = ("stock", "single4", "helpSpread", "single2", "Hyper", "spread4", "helpSingle", "spread2")
base_config = trial.config


def config(arm, variant="helper"):
    if arm in ("helpSingle", "helpSpread"):
        return variant, 4, arm[4:].lower()
    return base_config(arm)


@contextmanager
def plan(variant="helper"):
    with pinned(), patch.multiple(trial, ORDER=ORDER, config=partial(config, variant=variant)):
        yield


def capture(path, folder, driver, hyper, reverse, variant):
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "workers")
    require(not {"WIRELAB_CLAIM_MS", "WIRELAB_HELP_TRACE"}.intersection(os.environ), "trace")
    bins = {arm: folder/arm for arm in ("guard", variant, "stock")}
    bins["Hyper"] = hyper
    verify(bins)
    require(sha256(driver.read_bytes()).hexdigest() == load.DRIVER, "driver")
    with path.open("x") as stream:
        for n, arm in trial.schedule(reverse):
            name, width, _ = trial.config(arm)
            row = dict(round=n, arm=arm, driver=load.DRIVER, server_sha=PINS[name],
                       workers=[8//width]*width if width else [], slots=[1024//width]*width if width else [])
            try:
                row.update(trial.launch(bins, driver, arm))
            except (AssertionError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
            print(n, variant, arm, row.get("failure", "ok"), flush=True)
    verify(bins)
    require(sha256(driver.read_bytes()).hexdigest() == load.DRIVER, "changed driver")


def tails(rows):
    """Count 100ms prompt-scale excursions in three separate measurements."""
    return (sum(ns >= 100_000_000 for row in rows for ns in row["wave_ns"]),
            *(sum(row[name][2] >= 100_000 for row in rows)
              for name in ("dispatch_us", "write_us", "exchange_us")),
            *(round(max(row[name][2] for row in rows) / 1000, 3)
              for name in ("dispatch_us", "write_us", "exchange_us")))


def summarize(groups):
    print("order arm GET/s CPU-us dispatch-ms exchange-ms PSS-KiB")
    for n, block in enumerate(groups):
        for arm in ORDER:
            cols = [median(x) for x in zip(*map(metrics, block[arm]))]
            print(n, arm, *(round(cols[j], 3) for j in (0, 1, 3, 4, 6)))
    print("100ms: arm waves launches-dispatch launches-write launches-exchange max-dispatch-ms max-write-ms max-exchange-ms")
    for arm in ORDER:
        print(arm, *tails([row for group in groups for row in group[arm]]))
    print("arm control wins rate CPU dispatch exchange PSS")
    for helper, base in (("helpSingle", "single"), ("helpSpread", "spread")):
        for control in (base+"4", base+"2", "stock", "Hyper"):
            print(helper, control, *(round(x, 4) for x in report.paired(groups, helper, control)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=3, type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--with-reverse", type=Path)
    parser.add_argument("--reserve", action="store_true", help="Do not advertise a dual poll as a spare")
    args = parser.parse_args()
    variant = "reserve" if args.reserve else "helper"
    with plan(variant):
        if args.capture:
            capture(args.path, *(p.resolve() for p in args.capture), args.reverse, variant)
        with args.path.open() as stream:
            groups = [trial.read(stream, args.reverse)]
        if args.with_reverse:
            require(not args.reverse, "need forward first")
            with args.with_reverse.open() as stream:
                groups.append(trial.read(stream, True))
        print(variant, sum(row["checked"] for group in groups for arm in group.values() for row in arm), "checked")
        if not args.reverse:
            summarize(groups)
