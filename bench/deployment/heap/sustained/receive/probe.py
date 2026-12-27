"""Exercise the same compiled reader on small and large replies, then check its leases."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

from bench.csharp.idle_buffers.build import ROOT, build_probe
from bench.csharp.idle_buffers.capacity.build import HERE as APP, build_client
from bench.csharp.idle_buffers.capacity.run import measure
from ..run import orders

HERE = Path(__file__).resolve().parent
SIZES = (3, 65536)


def sources(work, name):
    root = work / name
    root.mkdir(parents=True)
    archive = subprocess.check_output(["git", "archive", "290d5859", "src/csharp", "examples/csharp",
                                       "tests/library/csharp", "comparison/boundary/csharp",
                                       "Directory.Build.props", "global.json"], cwd=ROOT)
    subprocess.run(["tar", "-x", "-C", root], input=archive, check=True)
    if name == "direct":
        subprocess.run(["patch", "-p1", "--fuzz=0", "-i", HERE / "direct.patch"], cwd=root, check=True)
    return root


def build(work):
    build_client(work)
    for name in ("stock", "direct"):
        root = sources(work / "sources", name)
        build_probe(work / name, [APP / "Program.cs.in", APP / "Boundary.cs.in"], [], root=root)


def schedule():
    for number, order in enumerate(orders(), 1):
        for size in SIZES if number % 2 else reversed(SIZES):
            for name in order:
                yield number, size, ("direct" if name == "lazy" else name)


def fingerprints(work):
    return {name: sha256((work / name / "publish/Http11.dll").read_bytes()).hexdigest()
            for name in ("stock", "direct")}


def run(work, output):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4:
        raise RuntimeError("need four available CPUs")
    ids = fingerprints(work)
    if ids["stock"] == ids["direct"]:
        raise RuntimeError("unchanged reader")
    with output.open("x") as stream:
        for number, size, name in schedule():
            print(number, size, name, flush=True)
            row = measure(work, name, size, cpus)
            row.update(round=number, size=size, server=name,
                       library=ids["stock" if name == "repeat" else name])
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
    if ids != fingerprints(work):
        raise RuntimeError("build changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        run(args.work.resolve(), args.output)
    else:
        build(args.work.resolve())
