"""Run each workload independently. Only the calls run uses tracing."""
import argparse
import json
import os
from pathlib import Path
import time
from unittest.mock import patch

from bench.csharp.idle_buffers.capacity.run import measure
from bench.deployment.heap.idle import quiet
from bench.deployment.run import SIZE, digest, launch, snapshot
from bench.scale.active import run as active
from ..receive import calls, probe
from ..run import checks, orders, COHORTS, WAVES, replace, watcher
from .build import ARMS


def identities(work, prompt):
    result = {}
    for name in ARMS:
        if prompt:
            folder = work / name / "publish"
            app, driver = "Probe", "load"
        else:
            folder = work / "sources" / name / "jit"
            app, driver = "Store", "active"
        config = json.loads((folder / f"{app}.runtimeconfig.json").read_text())
        if config["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
            raise ValueError("expected server GC")
        result[name] = dict(library=digest(folder / "Http11.dll"), app=digest(folder / (app + ".dll")),
                            client=digest(work / driver))
    if result["stock"]["library"] == result["late"]["library"]:
        raise ValueError("same reader in both builds")
    result["repeat"] = result["stock"]
    return result


def schedule(mode):
    if mode == "calls":
        for name in ("stock", "late", "late", "stock"):
            yield 0, name, 0
    else:
        for number, order in enumerate(orders(), 1):
            sizes = probe.SIZES if number % 2 else probe.SIZES[::-1]
            for size in sizes if mode == "prompt" else (0,):
                for name in order:
                    yield number, "late" if name == "lazy" else name, size


def waves(root):
    with launch(root, "shared") as (proc, port, pids), patch.object(active, "WAVES", WAVES):
        for cohort in range(1, COHORTS + 1):
            with patch.object(active, "store", active.store if cohort == 1 else replace):
                row = active.measure(proc, root / "active", port, SIZE, "C#")
            if row["status"] != "ok" or not watcher(proc.pid):
                raise ValueError(f"check watcher and status {row['status']}")
            time.sleep(1)
            row.update(clients=SIZE, cohort=cohort, closed_kib=snapshot(proc, pids))
            yield row


def run(work, mode):
    ids = identities(work, mode == "prompt")
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if mode == "prompt" and len(cpus) != 4:
        raise ValueError("need four CPUs")
    if mode == "check":
        for name in ARMS:
            checks(work / "sources" / name)
            print(name, "pipeline, replacement, lengths and histories passed")
        return
    with (work / (mode + ".jsonl")).open("x") as output:
        for number, name, size in schedule(mode):
            print(mode, number, name, size, flush=True)
            root = work / "sources" / ("stock" if name == "repeat" else name)
            if mode == "calls":
                samples = [calls.trial(root)]
            elif mode == "idle":
                samples = [quiet(root, "shared")]
            elif mode == "prompt":
                samples = [dict(size=size, **measure(work, name, size, cpus))]
            else:
                samples = waves(root)
            for sample in samples:
                sample.update(round=number, server=name, **ids[name])
                print(json.dumps(sample, separators=(",", ":")), file=output, flush=True)
    if identities(work, mode == "prompt") != ids:
        raise ValueError("build changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("mode", choices=("check", "calls", "idle", "trials", "prompt"))
    args = parser.parse_args()
    if not __debug__:
        parser.error("run with assertions")
    run(args.work.resolve(), args.mode)
