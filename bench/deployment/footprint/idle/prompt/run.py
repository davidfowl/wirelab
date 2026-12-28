"""One group per process. Alternate a four-worker reference around six triples."""
from itertools import permutations
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ...first_fill.writer.reconnect import run as harness

driver = harness.driver
ARMS = ("direct", "shipping", "copy")


def schedule():
    for batch, order in enumerate(permutations(ARMS), 1):
        arms = ("nginx", *order) if batch % 2 else (*order, "nginx")
        for arm in arms:
            yield batch, arm
    for batch, order in enumerate((ARMS[:2], ARMS[1::-1]), 1):
        for arm in order:
            yield batch, arm + "-probe"


def files():
    return {"nginx", "client", "copy/Store"} | {
        f"{arm}/{name}" for arm in ARMS[:2] for name in ("Store", "Probe", "jit/Http11.dll")
    }


def artifacts(root):
    return {key: driver.baseline.digest(root / key) for key in sorted(files())}


def timed_group(root, proc, ids, sample, lanes, last, probe):
    # Include the master and each nginx worker, just as for paced CPU.
    clocks = [driver.baseline.process_clock(pid) for pid in ids]
    start = sum(clock() for clock in clocks)
    group = harness.run_group(root, proc, ids, sample, lanes, last, probe)
    group["group_cpu_ns"] = sum(clock() for clock in clocks) - start
    return group


def distinct_builds(pins, same_library):
    if pins["copy/Store"] != pins["direct/Store"]:
        return False
    same = pins["direct/jit/Http11.dll"] == pins["shipping/jit/Http11.dll"]
    return same == same_library and len(set(pins.values())) == len(pins) - 1 - int(same)


def capture(root, *, same_library=False):
    if not __debug__ or os.sched_getaffinity(0) != driver.paced.SERVER:
        raise ValueError("need assertions and CPUs 0-3")
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "4" or any(
            k.upper().startswith(("DOTNET_GC", "COMPLUS_", "LD_PRELOAD")) for k in os.environ):
        raise ValueError("need four processors without runtime overrides")
    pins = artifacts(root)
    if not distinct_builds(pins, same_library):
        raise ValueError("unexpected artifact identities")
    with (harness.sizing(1), patch.object(driver, "cycle", timed_group),
          patch.object(driver.baseline, "store", harness.repeated.seed),
          (root / "trials.jsonl").open("x") as log):
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm in schedule():
            print(batch, arm, flush=True)
            row = dict(batch=batch, groups=1, waves_per_group=harness.waves(1),
                       senders=harness.PEERS, server=arm, cycles=[])
            try:
                driver.measure(root, arm, harness.PEERS, row)
                if row["binary"] != pins[driver.key(arm)]:
                    raise ValueError("executable changed")
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=log, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    if artifacts(root) != pins:
        raise ValueError("changed artifacts")


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve())
