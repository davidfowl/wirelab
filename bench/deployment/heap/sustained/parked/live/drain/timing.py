"""Measure waiting peers and fresh connections in separate undiagnosed processes."""
import argparse
from itertools import permutations
import json
import os
from pathlib import Path
import time
from unittest.mock import patch

from bench.deployment.heap.sustained.run import COHORTS, WAVES, checks, replace, watcher
from bench.deployment.run import SIZE, digest, launch, snapshot
from bench.library import process_clock
from bench.scale.active import run as active
from bench.scale.requests import run as requests
from bench.scale.run import store
from ..capture import identity
from .build import ARMS
from .sockets import sample

NAMES = ("stock", "split", "repeat")


def launches():
    for n, order in enumerate(permutations(NAMES), 1):
        for case in (("waves", "churn") if n % 2 else ("churn", "waves")):
            for name in order:
                yield n, case, name


def measure(work, root, case, out, info):
    with launch(root, "shared") as (proc, port, pids):
        cpu = process_clock(proc.pid)
        if case == "churn":
            store(port, bytes(range(3)))
        for cohort in range(1, COHORTS + 1):
            row = dict(info, cohort=cohort, case=case)
            before = cpu()
            if case == "waves":
                with patch.object(active, "store", store if cohort == 1 else replace):
                    row.update(clients=SIZE, **active.measure(proc, root / "active", port, SIZE, "C#"))
            else:
                row["status"] = requests.capture(row, work / "churn", port, pids)
            # The driver sees EOF before the server finishes draining. Include
            # warmup and a one-second recovery in a separate CPU interval.
            time.sleep(1)
            row.update(cycle_ns=cpu() - before, closed_kib=snapshot(proc, pids),
                       sockets=sample(proc.pid, port), watcher=watcher(proc.pid))
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
            if row["status"] != "ok" or not row["watcher"]:
                raise RuntimeError(f"{case} incomplete, keep the failed row")


def run(work):
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("use assertions and four CPUs")
    builds = {name: identity(work / name) for name in ARMS}
    churn = digest(work / "churn")
    for name in ARMS:
        checks(work / name)
    with (work / "timing.jsonl").open("x") as out, patch.object(active, "WAVES", WAVES):
        for number, case, name in launches():
            arm = "stock" if name == "repeat" else name
            print(number, case, name, flush=True)
            info = dict(round=number, server=name, churn=churn, **builds[arm])
            measure(work, work / arm, case, out, info)
            if builds[arm] != identity(work / arm) or churn != digest(work / "churn"):
                raise ValueError("build changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    run(parser.parse_args().work.resolve())
