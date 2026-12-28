"""Same admission, terminal and warmed-connection checks as #374."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import subprocess
from unittest.mock import patch

from bench.scale.rattle_active_skew import load, report, trial
from bench.scale.rattle_claim_expiry import admission, pins
from bench.scale.rattle_ready_helper import active, admission as guarded, terminal
from bench.scale.rattle_watches.trial import require, metrics

PROBE = "0c1c5cd5acf8a704a17779e5cca2a8f8c1567812f4fe239fd289c128c9a5265e"
ORDER = ("stock", "single4", "reserveSpread", "probeSingle", "Hyper", "spread4", "reserveSingle", "probeSpread")


def config(arm):
    for prefix in ("probe", "reserve"):
        if arm.startswith(prefix):
            return prefix, 4, arm[len(prefix):].lower()
    return active.base_config(arm)


@contextmanager
def plan():
    with guarded.pinned(), patch.dict(pins.PINS, probe=PROBE), patch.multiple(
            trial, ORDER=ORDER, config=config), patch.object(admission, "ARMS", ("guard", "probe")):
        yield


def clean():
    require(__debug__ and not {"WIRELAB_CLAIM_MS", "WIRELAB_HELP_TRACE",
            "WIRELAB_PROBE_TRACE", "WIRELAB_NO_PROBE"}.intersection(os.environ), "trace or delay")


def setup(driver):
    clean()
    require(os.sched_getaffinity(0) == set(range(4)), "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "workers")
    require(sha256(driver.read_bytes()).hexdigest() == load.DRIVER, "driver")


def capture(path, folder, driver, hyper, reverse):
    setup(driver)
    bins = {arm: folder/arm for arm in ("guard", "probe", "reserve", "stock")}
    bins["Hyper"] = hyper
    pins.verify(bins)
    with path.open("x") as stream:
        for n, arm in trial.schedule(reverse):
            name, width, _ = config(arm)
            row = dict(round=n, arm=arm, driver=load.DRIVER, server_sha=pins.PINS[name],
                       workers=[8//width]*width if width else [], slots=[1024//width]*width if width else [])
            try:
                row.update(trial.launch(bins, driver, arm))
            except (AssertionError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
            print(n, arm, row.get("failure", "ok"), flush=True)
    pins.verify(bins)
    setup(driver)


def summarize(groups):
    print("order arm GET/s CPU-us dispatch-ms exchange-ms PSS-KiB")
    for n, block in enumerate(groups):
        for arm in ORDER:
            cols = [median(x) for x in zip(*map(metrics, block[arm]))]
            print(n, arm, *(round(cols[j], 3) for j in (0, 1, 3, 4, 6)))
    print("100ms: arm waves launches-dispatch launches-write launches-exchange max-dispatch-ms max-write-ms max-exchange-ms")
    for arm in ORDER:
        print(arm, *active.tails([row for group in groups for row in group[arm]]))
    print("arm control wins rate CPU dispatch exchange PSS")
    for shape in ("Single", "Spread"):
        arm = "probe"+shape
        for control in ("reserve"+shape, shape.lower()+"4", "stock", "Hyper"):
            print(arm, control, *(round(x, 4) for x in report.paired(groups, arm, control)))
    print("probe/control: comparable pairs where higher rate coincides with lower dispatch, exchange, CPU")
    for shape in ("Single", "Spread"):
        for control in ("reserve"+shape, "Hyper"):
            pairs = [(metrics(x), metrics(y)) for group in groups
                     for x, y in zip(group["probe"+shape], group[control], strict=True)]
            print(shape, control, *(sum((x[0]-y[0])*(x[i]-y[i]) < 0 for x, y in pairs)
                                     for i in (3, 4, 1)))


def run(args):
    path = args.path
    if args.capture:
        clean()
        sources = [p.resolve() for p in args.capture]
        if args.mode == "admission":
            admission.capture(path, *sources)
        elif args.mode == "terminal":
            terminal.capture(path, *sources, "probe")
        else:
            capture(path, *sources, args.reverse)
    if args.mode == "admission":
        with path.open() as stream:
            return guarded.replay(stream)
    if args.mode == "terminal":
        print(terminal.check(json.loads(path.read_text()), "probe"))
        return 0
    with path.open() as stream:
        groups = [trial.read(stream, args.reverse)]
    if args.with_reverse:
        require(not args.reverse, "forward first")
        with args.with_reverse.open() as stream:
            groups.append(trial.read(stream, True))
    print(sum(row["checked"] for group in groups for arm in group.values() for row in arm), "checked")
    if not args.reverse:
        summarize(groups)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["terminal", "admission", "active"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs="+", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--with-reverse", type=Path)
    args = parser.parse_args()
    if args.mode != "active" and (args.reverse or args.with_reverse):
        parser.error("reverse applies to the active trial")
    if args.capture and len(args.capture) != (3 if args.mode == "active" else 1):
        parser.error("supply the binary directory plus driver and Hyper for active")
    with plan():
        raise SystemExit(run(args))
