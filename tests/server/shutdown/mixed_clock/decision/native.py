"""Unforced .NET stops during two foreground compiler actions on a disposable tree."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from .. import build_load
from .capture import observe


def run(app, tree, command, count):
    passed = True
    with (ExitStack() as stack, patch.object(build_load, "trial", observe)):
        def launch(cmd, folder):
            return stack.enter_context(subprocess.Popen(cmd, cwd=tree / folder, stdout=sys.stderr))
        jobs = {"rattle": launch(command, "src/rattle"),
                "blood": launch(["blood", "build", "-o", "checks"], "tests/library/blood")}
        for _ in range(count):
            row = build_load.measure(app, True, jobs, detail=True)
            passed &= "error" not in row["verdict"]
            print(json.dumps(row, separators=(",", ":")), flush=True)
        for name, job in jobs.items():
            if job.wait(timeout=1200):
                raise RuntimeError(f"{name} build failed")
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stops", type=int, default=4)
    parser.add_argument("app", type=Path)
    parser.add_argument("tree", type=Path)
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()
    if args.stops < 1 or os.getenv("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use positive stops and DOTNET_PROCESSOR_COUNT=2")
    raise SystemExit(int(not run(args.app.resolve(), args.tree.resolve(), args.command, args.stops)))
