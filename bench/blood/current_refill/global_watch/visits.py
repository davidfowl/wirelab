"""Untimed evidence that borrowed visits actually run in their original room."""
from argparse import ArgumentParser
from functools import partial
from hashlib import sha256
import json
import os
from time import monotonic_ns
from pathlib import Path
from tempfile import TemporaryFile
from unittest.mock import patch

from . import floating
from .floating import build, change

PIN = "8cf07f3674ffcd7dbbb6cdd4dfe5da306169e09ce6626080270881ee8398c53f"


def log(src):
    # Add marks to help_here after the aside lock, never to borrow_ready.
    for start in ("priv fn help_here<", "priv fn helper<", "pub fn listen_four<"):
        [line] = [s for s in src.splitlines() if s.startswith(start)]
        src = change(src, line, change(line, " needs { ", " needs { std.sys.Stdio, "))
    src = change(src, "priv fn help_here<H: ?Discard + Handler + std.Shareable>(",
                 "priv fn help_here<H: ?Discard + Handler + std.Shareable>(worker: u64, part: u64, ")
    src = change(src, "priv fn helper<H: ?Discard + Handler + std.Shareable>(",
                 "priv fn helper<H: ?Discard + Handler + std.Shareable>(worker: u64, ")
    for worker, task in enumerate("pqrs"):
        src = change(src, f"let {task} = fork {{ helper(a,", f"let {task} = fork {{ helper({worker}, a,")
    for part in "abcd":
        src = change(src, f"help_here({part},", f"help_here(worker, part, {part},")
    before, rest = src.split("priv fn help_here<")
    here, tail = rest.split("priv fn helper<")
    visit = "        visit_guest(listener, options, app, control, budget, move guest)"
    here = change(here, visit, """        let key = guest.place
        let began = guest.began
        let used = guest.used
        let start = std.sys.Clock.now()
""" + visit + r"""
        let finish = std.sys.Clock.now()
        std.sys.Stdio.write_out("$worker $part $key $began $used $start $finish\n") ?? ()""")
    return before + "priv fn help_here<" + here + "priv fn helper<" + tail


def marked(out):
    worker = floating.workers
    host = floating.host

    def wrapper(src):
        return change(host(src), "group: view std.sync.Shared<wire.Directory>) needs { ",
                      "group: view std.sync.Shared<wire.Directory>) needs { std.sys.Stdio, ")

    with patch.object(floating, "workers", lambda src: log(worker(src))), patch.object(floating, "host", wrapper):
        build.build(out.resolve(), guarded=True, floating=True)


def capture(path, binary, driver):
    from . import demand
    require = demand.require
    require(__debug__ and os.sched_getaffinity(0) == set(range(4))
            and os.environ["GOMAXPROCS"] == "4", "runtime")
    with path.open("x") as out:
        for shape in ("single", "spread"):
            require(sha256(binary.read_bytes()).hexdigest() == PIN, "marked build")
            require(sha256(driver.read_bytes()).hexdigest() == demand.DRIVER, "driver")
            row = dict(shape=shape, server=PIN, driver=demand.DRIVER)
            stamps = []
            observe = demand.ownership

            def bracket(*args):
                if stamps:
                    stamps.append(monotonic_ns())
                owners = observe(*args)
                if not stamps:
                    stamps.append(monotonic_ns())
                return owners

            with TemporaryFile() as log, patch.object(demand, "hosted", partial(demand.hosted, output=log)), \
                    patch.object(demand, "ownership", bracket):
                try:
                    row.update(demand.trial(binary, driver, None, 4, 8, shape, fixed=True))
                except (ValueError, AssertionError, RuntimeError, OSError) as error:
                    row.update(failure=repr(error))
                log.seek(0)
                marks = log.read().decode().splitlines()
            print(json.dumps(dict(row, window=stamps, marks=marks)), file=out, flush=True)


def helpers(row, shape):
    from . import demand
    require = demand.require
    require(row["server"] == PIN and row["driver"] == demand.DRIVER and row["shape"] == shape, "pins")
    demand.validate(row, 1, 4, shape)
    left, right = row["window"]
    require(0 < left < right, "window")
    workers, parts = [0] * 4, [0] * 4
    last = {}
    changes = []
    for line in row["marks"]:
        worker, part, slot, began, used, start, end = map(int, line.split())
        require(0 <= worker < 4 and 0 <= part < 4 and 0 <= slot < 256
                and 0 < began <= start < end and used >= 0, "mark")
        if left <= start and end <= right:
            changes.append((start, 1, worker, part, slot))
            changes.append((end, -1, worker, part, slot))
            workers[worker] += 1
            parts[part] += 1
    peak = 0
    for _, delta, worker, part, slot in sorted(changes):
        key = (part, slot)
        if delta == 1:
            require(key not in last and worker not in last.values(), "overlap")
            last[key] = worker
            peak = max(peak, len(last))
        else:
            require(last.pop(key, None) == worker, "unpaired")
    require(peak > 0 and not last, "missing work")
    return workers, parts, peak


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--capture", nargs=2, type=Path, metavar=("MARKED", "DRIVER"))
    args = p.parse_args()
    if args.build:
        marked(args.out)
    else:
        if args.capture:
            capture(args.out, *(path.resolve() for path in args.capture))
        for line, shape in zip(args.out.read_text().splitlines(), ("single", "spread"), strict=True):
            print(shape, *helpers(json.loads(line), shape))
