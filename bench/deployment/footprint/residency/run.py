"""Observe an unchanged Native AOT listener past its last disconnect."""
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

from ..first_fill.writer.reconnect import run as turnover
from . import maps

driver = turnover.driver
baseline = driver.baseline
EXTRA_SECONDS = 5
ARTIFACTS = ("client", "stock/Store", "stock/Probe", "stock/jit/Http11.dll")


def artifacts(root):
    return {key: baseline.digest(root / key) for key in ARTIFACTS}


def schedule():
    first = [(1, "stock"), (7, "stock"), (1, "stock-probe"), (7, "stock-probe")]
    for batch, order in enumerate((first, first[::-1]), 1):
        for count, arm in order:
            yield batch, count, arm


measure_stock = driver.measure
rollup = baseline.pss


def measure(root, arm, lanes, row):
    # One mapping walk immediately after each rollup. These include idle,
    # warm, end, quiet, drained, empty, settled and any post-GC readings.
    row["maps"] = []

    def observe(ids):
        pid, = ids
        value = rollup(ids)
        row["maps"].append(maps.snapshot(pid))
        return value

    with patch.object(baseline, "pss", observe):
        measure_stock(root, arm, lanes, row)


def group(root, proc, ids, sample, lanes, last, probe):
    # Keep the existing warmup, paced waves, quiet wait and final sweep.
    # The sampling closure still reads the diagnostic counters. Passing
    # False here disables *both* earlier forced collections.
    result = turnover.repeated.cycle(root, proc, ids, sample, lanes, last, False)
    if not last:
        return result

    def empty(action=None):
        if proc.poll() is not None or baseline.identity(proc.pid) != ids:
            raise ValueError("listener changed")
        driver.drained(ids)
        gc = baseline.run.counters(proc, action) if action else None
        point = dict(peers=driver.drained(ids), pss=baseline.pss(ids))
        if gc is not None:
            point["gc"] = gc
        return point

    # No forced collection, trim, restart or client traffic during the pause.
    start = time.monotonic_ns()
    time.sleep(EXTRA_SECONDS)
    result["extra_ns"] = time.monotonic_ns() - start
    result["settled"] = empty("sample" if probe else None)
    if probe:
        result["after_gc"] = empty("collect")
    return result


if __name__ == "__main__":
    if any(k.startswith(("MALLOC_", "GLIBC_TUNABLES", "LD_PRELOAD")) for k in os.environ):
        raise ValueError("unexpected allocator settings")
    root, output = (Path(x).resolve() for x in sys.argv[1:])
    with patch.object(turnover, "run_group", group), patch.object(driver, "measure", measure):
        turnover.collect(root, output, schedule(), artifacts)
