"""Run each graph in a new server. Keep only the existing reader's aggregate counts."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from bench.deployment.heap.capture import session
from bench.deployment.heap.sustained.parked.measure import READER
from bench.deployment.run import digest
from .report import PINS, schedule

OWNER = Path(__file__).resolve().parents[3] / 'Reader/bin/Release/net11.0/Reader.dll'


def identity(root):
    config = json.loads((root / "jit/Store.runtimeconfig.json").read_text())
    if config["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("expected server GC")
    return {k: digest(root / path) for k, path in
            (("library", "jit/Http11.dll"), ("app", "jit/Store.dll"), ("client", "active"),
             ("config", "jit/Store.runtimeconfig.json"))}


def run(work, ready, owners):
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "4" or len(os.sched_getaffinity(0)) != 4:
        raise ValueError("use four CPUs and DOTNET_PROCESSOR_COUNT=4")
    samples = schedule(ready)
    name = "ready.jsonl" if ready else "graphs.jsonl"
    if owners:
        samples = [(1, phase, PINS[1]) for phase in ("open", "closed")]
        name = "owners.jsonl"
    with (work / name).open("x") as out:
        for batch, phase, pin in samples:
            root = work / pin[:8]
            builds = identity(root)
            with TemporaryDirectory(dir=None if owners else work) as temp:
                folder = Path(temp)
                sample = session(root, folder, phase, owners)
                if owners:
                    sample["owners"] = json.loads(subprocess.check_output(
                        ["dotnet", OWNER, "heap", folder / "heap.dmp"]))
                graph = json.loads(subprocess.check_output(["dotnet", READER, folder / "live.gcdump"]))
            if builds != identity(root):
                raise ValueError("build changed")
            row = dict(batch=batch, pin=pin, **builds, **sample, **graph)
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
            print(batch, phase, pin[:8], row["bytes"], row["groups"].get("wire"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    if not __debug__:
        parser.error("enable response checks")
    os.umask(0o077)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ready", action="store_true")
    mode.add_argument("--owners", action="store_true")
    args = parser.parse_args()
    run(args.work.resolve(), args.ready, args.owners)
