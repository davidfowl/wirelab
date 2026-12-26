"""Unforced .NET stops during two foreground compiler actions on a disposable tree."""
import argparse
from contextlib import ExitStack, redirect_stdout
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch

from .. import build_load
from .capture import observe


def theorem(tree, graph):
    """Run the same plan audit as the ordinary build before selecting the library."""
    tools = runpy.run_path(str(build_load.ROOT / "evidence/check-rattle-plan.py"))
    with redirect_stdout(sys.stderr):
        tools["audit"](graph, tree / "src/rattle")
    [target] = [t["id"] for t in graph["targets"] if t["label"] == "//:http11"]
    [action] = [a for a in graph["actions"]
                if a["targetId"] == target and a["mnemonic"] == "RattleTheorem"]
    cmd = action["arguments"]
    if cmd[1:4] != ["theorem", "--crate-name", "http11"]:
        raise ValueError("wrong native action")
    return cmd, {v["key"]: v["value"] for v in action.get("environmentVariables", [])}


def run(app, tree, graph, count):
    command, env = theorem(tree, graph)
    passed = True
    with (ExitStack() as stack, patch.object(build_load, "trial", observe)):
        def launch(cmd, folder, env=None):
            return stack.enter_context(subprocess.Popen(cmd, cwd=tree / folder, env=env, stdout=sys.stderr))
        jobs = {"rattle": launch(command, "src/rattle", os.environ | env),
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
    parser.add_argument("graph", type=Path, help="Bazel JSON action graph from the disposable build")
    args = parser.parse_args()
    if args.stops < 1 or os.getenv("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use positive stops and DOTNET_PROCESSOR_COUNT=2")
    raise SystemExit(int(not run(args.app.resolve(), args.tree.resolve(), json.loads(args.graph.read_text()), args.stops)))
