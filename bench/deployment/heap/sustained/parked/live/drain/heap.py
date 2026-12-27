"""Bracket private diagnostic snapshots with independent Linux socket counts."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

from bench.deployment.heap.capture import traffic
from bench.deployment.heap.sustained.run import watcher
from bench.deployment.run import launch, snapshot
from ..capture import identity, OWNER, READER
from .build import ARMS
from .sockets import sample


def schedule():
    for batch, arms in enumerate((ARMS, ARMS[::-1]), 1):
        for phase in ("open", "closed"):
            for arm in arms:
                yield batch, phase, arm


def collect(root, folder, phase):
    graph, dump = folder / "live.gcdump", folder / "heap.dmp"
    with launch(root, "shared") as (proc, port, pids):
        def capture():
            row["before"] = sample(proc.pid, port)
            subprocess.run(["dotnet-gcdump", "collect", "-p", str(proc.pid), "-o", graph],
                           check=True, timeout=45)
            row["between"] = sample(proc.pid, port)
            subprocess.run(["dotnet-dump", "collect", "-p", str(proc.pid), "--type", "Heap",
                            "-o", dump], check=True, timeout=60)
            row["after"] = sample(proc.pid, port)

        time.sleep(1)
        row = dict(ready_kib=snapshot(proc, pids), watcher=watcher(proc.pid))
        with traffic(root, port) as checked:
            row.update(checked=checked, open_kib=snapshot(proc, pids))
            if phase == "open":
                capture()
        time.sleep(1)
        if phase == "closed":
            row["closed_kib"] = snapshot(proc, pids)
            capture()
    row.update(json.loads(subprocess.check_output(["dotnet", READER, graph])))
    for key, mode in (("owners", "heap"), ("methods", "methods")):
        row[key] = json.loads(subprocess.check_output(["dotnet", OWNER, mode, dump]))
    return row


def run(work):
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("use assertions and four CPUs")
    with (work / "heap.jsonl").open("x") as out:
        for batch, phase, arm in schedule():
            root = work / arm
            before = identity(root)
            with TemporaryDirectory() as tmp:
                row = collect(root, Path(tmp), phase)
            if identity(root) != before:
                raise ValueError("changed build")
            row.update(batch=batch, phase=phase, arm=arm, **before)
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
            print(batch, phase, arm, row["after"], row["methods"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    os.umask(0o077)
    run(parser.parse_args().work.resolve())
