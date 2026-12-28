"""Eight Native AOT configurations. Reconnect every client twice per process."""
from functools import partial
from itertools import permutations
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

from .. import run as budget
from ..paced import run as parent
from ...first_fill.paced.retained import run as retained
from ...first_fill.writer.growth.run import PAYLOAD
from ...report import require
from .inputs import artifacts

# Bits from high to low are application, library and Gen 0 budget.
ARMS = ("stock", "stock2", "library", "library2", "projected", "projected2", "combined", "combined2")
WAVES, GROUPS, PEERS = 16, 3, 1000
QUIET_NS = 250_000_000
base, pace = retained.baseline, retained.paced
timing = pace.clocks.summarize


def schedule(probe):
    if probe:
        yield from ((0, arm) for arm in ARMS)
        return
    # Mirror each order so every variant has the same mean run position.
    a = ("stock", "library2", "projected", "combined2", "stock2",
         "combined", "repeat", "projected2", "library")
    b = ("projected2", "stock2", "repeat", "library", "combined",
         "projected", "library2", "stock", "combined2")
    for batch, order in enumerate((a, b, b[::-1], a[::-1]), 1):
        yield from ((batch, arm) for arm in order)


def jobs(mode):
    if mode == "confirm":
        for batch, order in enumerate(permutations(("stock", "library2", "repeat")), 1):
            for lanes in ((4, PEERS) if batch % 2 else (PEERS, 4)):
                for arm in order:
                    yield batch, arm, lanes
    else:
        for batch, arm in schedule(mode == "probe"):
            yield batch, arm, PEERS


def settings(arm):
    if arm == "stock3":
        return {"DOTNET_GCGen0MaxBudget": hex(3 * budget.MIB)}
    return {"DOTNET_GCGen0MaxBudget": hex(2 * budget.MIB)} if arm.endswith("2") else {}


def key(arm, probe):
    variant = "stock" if arm in ("repeat", "stock3") else arm.removesuffix("2")
    return variant + ("/Probe" if probe else "/Store")


def deadlines(trace, size, count, *, lanes):
    return dict(progress=parent.progress(trace, lanes), **timing(trace, size, count))


def measure(root, arm, probe, pins, lanes):
    name = key(arm, probe)
    kind = "probe" if probe else "ordinary"
    exe = root / f"{name.split('/')[0]}-{kind}/app/Store"
    cmd = ["env", *(f"{k}={v}" for k, v in settings(arm).items()), exe, str(base.PORT), "1024"]
    with base.port_lock(base.PORT), base.run.child(cmd) as proc:
        base.run.ready(proc)
        config = budget.config(proc) if probe else None
        ids = base.identity(proc.pid)
        binary = base.digest(Path(f"/proc/{proc.pid}/exe"))
        require(binary == pins[name] and len(ids) == 1, "host identity")

        def sample(*, empty=False):
            peers = retained.drained(ids) if empty else base.connected(ids)
            point = dict(peers=peers, pss=base.pss(ids))
            if probe:
                point["gc"] = base.run.counters(proc, "sample")
            return point

        idle = sample(empty=True)
        base.store(base.PORT, PAYLOAD)
        cycles = []
        clock = base.process_clock(proc.pid)
        start = clock()
        for _ in range(GROUPS):
            before = pace.throttling()
            # The final GET and the drain check run on every group. Leave
            # the optional forced collection and long idle control disabled.
            group = retained.cycle(root, proc, ids, sample, lanes, False, probe)
            delta = pace.throttling()
            delta.subtract(before)
            cycles.append(dict(group, cgroup=dict(delta), senders=lanes,
                               interval_ns=pace.clocks.INTERVAL_NS,
                               server_cpus=sorted(pace.SERVER), driver_cpus=sorted(pace.DRIVER)))
        total = clock() - start
        then = time.monotonic_ns()
        time.sleep(QUIET_NS / 1e9)
        quiet = time.monotonic_ns() - then
        empty = sample(empty=True)
        require(proc.poll() is None and base.identity(proc.pid) == ids, "process changed")
    return dict(binary=binary, settings=settings(arm), config=config, idle=idle,
                total_cpu_ns=total, cycles=cycles, quiet_ns=quiet, empty=empty)


def capture(root, mode, *, output=None):
    require(mode in ("probe", "trials", "confirm"), "unknown capture mode")
    require(__debug__ and os.sched_getaffinity(0) == pace.SERVER
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "4", "four server CPUs and assertions")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD"))
                    for k in os.environ), "runtime overrides")
    pins = artifacts(root)
    probe = mode == "probe"
    with ((output or root / f"{mode}.jsonl").open("x") as out, patch.object(retained, "WAVES", WAVES),
          patch.object(pace.clocks, "WAVES", WAVES)):
        print(json.dumps(pins), file=out, flush=True)
        for batch, arm, lanes in jobs(mode):
            print(batch, arm, lanes, flush=True)
            row = dict(batch=batch, arm=arm)
            try:
                with patch.object(pace.clocks, "summarize", partial(deadlines, lanes=lanes)):
                    row.update(measure(root, arm, probe, pins, lanes))
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
    require(artifacts(root) == pins, "artifacts changed")


if __name__ == "__main__":
    os.umask(0o077)
    capture(Path(sys.argv[1]).resolve(), sys.argv[2])
