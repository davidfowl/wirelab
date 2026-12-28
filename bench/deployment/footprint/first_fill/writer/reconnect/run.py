"""Hold all verified GETs constant while varying connection turnover."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ..repeated import run as repeated

driver = repeated.retained
run_group = repeated.cycle
PEERS = driver.PEERS
GETS = 98  # Includes warmup and the final checked reply on each connection.
GROUPS = (1, 2, 7)
ARMS = ("stock", "stock-probe")


def schedule():
    for batch, groups, arms in ((1, GROUPS, ARMS), (2, GROUPS[::-1], ARMS[::-1])):
        for count in groups:
            for arm in arms:
                yield batch, count, arm


def waves(count):
    total, extra = divmod(GETS, count)
    if extra or total < 3:
        raise ValueError("cannot partition requests exactly")
    return total - 2


@contextmanager
def sizing(count):
    # The retained driver and its clock checks historically fixed both
    # dimensions. Scope their overrides to one serial launch.
    with (patch.object(driver, "CYCLES", count),
          patch.object(driver, "WAVES", waves(count)),
          patch.object(driver.paced.clocks, "WAVES", waves(count))):
        yield


def timed_group(root, proc, ids, sample, lanes, last, probe):
    clock = driver.baseline.process_clock(proc.pid)
    start = clock()
    result = run_group(root, proc, ids, sample, lanes, last, probe)
    result["group_cpu_ns"] = clock() - start
    return result


def collect(root, output, plan, artifacts):
    if not __debug__ or os.sched_getaffinity(0) != driver.paced.SERVER:
        raise ValueError("need assertions and CPUs 0-3")
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "4" or any(
            k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("need four processors, no GC overrides")
    pins = artifacts(root)
    with ((output / "trials.jsonl").open("x") as log, patch.object(driver, "cycle", timed_group),
          patch.object(driver.baseline, "store", repeated.seed)):
        print(json.dumps(pins), file=log, flush=True)
        for batch, count, arm in plan:
            print(batch, count, arm, flush=True)
            host = "stock" if arm == "repeat" else arm
            row = dict(batch=batch, groups=count, waves_per_group=waves(count),
                       senders=PEERS, server=arm, cycles=[])
            try:
                with sizing(count):
                    driver.measure(root, host, PEERS, row)
                if row["binary"] != pins[driver.key(host)]:
                    raise ValueError("executable changed")
            except Exception as exc:
                print(json.dumps(dict(row, failed=type(exc).__name__)), file=log, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    if artifacts(root) != pins:
        raise ValueError("artifact changed")


def original(root):
    pins = driver.artifacts(root, nginx=True)
    for name in ("probe.jsonl", "trials.jsonl"):
        if pins != repeated.read(root / name)[0]:
            raise ValueError("changed 1 KiB build")
    return pins


if __name__ == "__main__":
    root, output = [Path(p).resolve() for p in sys.argv[1:]]
    collect(root, output, schedule(), original)
