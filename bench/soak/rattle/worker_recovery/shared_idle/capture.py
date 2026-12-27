"""Combine existing cold trials. Observe the child only after the normal quiet RSS sample."""
import argparse
import asyncio
import json
from pathlib import Path
from unittest.mock import patch

from bench.soak import run
from ..allocation.measure import EXTRA, ExtraClock
from ..burst.measure import compare, WORK
from ..cold_get.capture import roster
from ..live_buffer.body_size.workers.maps.observe import measure
from ..report import require
from ..room.eight.refund.parked.capture import pins
from ..turnover.measure import payloads

ARMS = ("ordinary", "shared", "both")
PLAN = {"fixed": WORK["fixed"], **EXTRA}


def capture(apps, folder, reverse):
    folder.mkdir()
    binaries = dict(zip(ARMS, apps, strict=True))
    before = {name: pins("Rattle", app) for name, app in binaries.items()}
    order = ARMS[::-1] if reverse else ARMS
    memory = run.memory
    pending = None
    identity = None
    written = 0

    def prepare(work, start, build, scenario):
        nonlocal identity
        identity = None
        period = 0

        def settle(port, pid):
            nonlocal pending, period
            require(pending is None, "missing quiet measurement")
            require(asyncio.run(run.ask(port, b"/settle")) == b"", "settlement response")
            pending = pid, work, start, build, period
            period += 1
        return scenario, settle

    def read(pid, file, key):
        nonlocal pending, identity, written
        value = memory(pid, file, key)
        if pending is not None:
            child, work, start, build, period = pending
            require((pid, file, key) == (child, "status", "VmRSS"), "wrong quiet reading")
            begin, end, groups = measure(pid)
            tasks = roster(pid)
            if identity is None:
                identity = tuple(tasks)
            require(tuple(tasks) == identity and len(tasks) == run.WORKERS + 1, "changed task roster")
            row = dict(work=work, start=start, build=build, period=period, quiet_kib=value,
                       scan_ns=end - begin, groups=groups, tasks=list(tasks.values()))
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
            pending = None
            written += 1
        return value

    payloads()
    with (folder / "quiet.jsonl").open("x") as log, patch.object(run, "memory", read):
        rc = compare(binaries, folder / "work", order=order, work=PLAN,
                     observe=ExtraClock, prepare=prepare)
    require(pending is None and written == len(ARMS) * sum(plan[1] for plan in PLAN.values()),
            "missing mapping sample")
    require(before == {name: pins("Rattle", app) for name, app in binaries.items()}, "changed builds")
    return rc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ARMS:
        parser.add_argument(name, type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture([args.ordinary, args.shared, args.both], args.folder, args.reverse))
