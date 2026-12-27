"""Collect paired GC graphs and identify suspended methods in separate private heap dumps."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..capture import OWNER, READER, identity, session
from ..report import schedule


def collect(work):
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "4" or len(os.sched_getaffinity(0)) != 4:
        raise ValueError("use four CPUs and DOTNET_PROCESSOR_COUNT=4")
    with (work / "methods.jsonl").open("x") as out:
        for batch, phase, pin in schedule():
            root = work / pin[:8]
            builds = identity(root)
            with TemporaryDirectory() as temp:
                folder = Path(temp)
                sample = session(root, folder, phase, True)
                dump = folder / "heap.dmp"
                graph = json.loads(subprocess.check_output(["dotnet", READER, folder / "live.gcdump"]))
                for key, mode in (("owners", "heap"), ("methods", "methods")):
                    sample[key] = json.loads(subprocess.check_output(["dotnet", OWNER, mode, dump]))
            if identity(root) != builds:
                raise ValueError("build changed")
            row = dict(batch=batch, pin=pin, **builds, **sample, **graph)
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
            print(batch, phase, pin[:8], row["methods"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    if not __debug__:
        parser.error("enable response checks")
    os.umask(0o077)
    collect(parser.parse_args().work.resolve())
