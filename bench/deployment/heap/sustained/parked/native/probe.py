"""Repeat the four-sender allocation probe with the compiled Native AOT app."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench.csharp.idle_buffers.capacity import run as capacity
from bench.csharp.idle_buffers.capacity.build import HERE as APP, build_client
from bench.deployment.run import digest
from ..measure import schedule
from .build import ARMS, extract, publish, verify


def build(work):
    build_client(work)
    for name in ARMS:
        output = work / name / "publish"
        output.mkdir(parents=True)
        with TemporaryDirectory(dir=work) as folder:
            tree = Path(folder)
            extract(tree, name)
            project = tree / "tests/library/probe"
            project.mkdir()
            shutil.copy(project.parent / "csharp/Checks.csproj", project / "Probe.csproj")
            for source in ("Program.cs", "Boundary.cs"):
                shutil.copy(APP / (source + ".in"), project / source)
            publish(project, output)
            rsp = project / "obj/Release/net11.0/linux-x64/native/Probe.ilc.rsp"
            library, = [Path(k[3:]) for k in rsp.read_text().splitlines()
                        if k.startswith("-r:") and k.endswith("/Http11.dll")]
            shutil.copy(library, output / "Http11.dll")
        verify(output / "Probe", name == "split")
        subprocess.run([output / "Probe", "check"], timeout=15, check=True)


def measure(work):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4:
        raise ValueError("expected four CPUs")
    original = capacity.child

    # Keep the same barriers, response checks and process counters. Only
    # change the server command from dotnet Probe.dll to the native Probe.
    def child(affinity, program, *args):
        if program == "dotnet":
            dll, size = args
            if dll.name != "Probe.dll":
                raise ValueError("unexpected server launch")
            return original(affinity, dll.with_suffix(""), size)
        return original(affinity, program, *args)

    def identity(name):
        folder = work / ("stock" if name == "repeat" else name) / "publish"
        return dict(library=digest(folder / "Http11.dll"), app=digest(folder / "Probe"),
                    client=digest(work / "load"), build_id=verify(folder / "Probe", name == "split"))

    ids = {name: identity(name) for name in ARMS}
    with (work / "prompt.jsonl").open("x") as stream, patch.object(capacity, "child", child):
        for number, size, name in schedule():
            print(number, size, name, flush=True)
            row = capacity.measure(work, name, size, cpus)
            row.update(round=number, size=size, server=name, **ids["stock" if name == "repeat" else name])
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
    if ids != {name: identity(name) for name in ARMS}:
        raise ValueError("probe changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("mode", choices=("build", "measure"))
    args = parser.parse_args()
    (build if args.mode == "build" else measure)(args.work.resolve())
