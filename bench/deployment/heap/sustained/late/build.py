"""Build a matched stock and late-renting store, plus constant-body allocation probes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess

from bench.csharp.idle_buffers.build import ROOT, build_probe
from bench.csharp.idle_buffers.capacity.build import HERE as APP, build_client

BASE = "b71e003cd1993d7281d18489f3b06adf1bf65a1a"
HERE = Path(__file__).resolve().parent
ARMS = ("stock", "late")


def publish(work, arm):
    root = work / "sources" / arm
    root.mkdir(parents=True)
    archive = subprocess.check_output(["git", "archive", BASE, "src/csharp", "examples/csharp",
                                       "comparison/boundary/csharp", "Directory.Build.props",
                                       "global.json"], cwd=ROOT)
    subprocess.run(["tar", "-x", "-C", root], input=archive, check=True)
    if arm == "late":
        subprocess.run(["patch", "--batch", "-p1", "--fuzz=0", "-i", HERE / "late.patch"],
                       cwd=root, check=True)
    subprocess.run(["dotnet", "publish", "comparison/boundary/csharp", "-c", "Release",
                    "--disable-build-servers", "-o", root / "jit"], cwd=root, check=True)
    (root / "active").symlink_to(work / "active")
    build_probe(work / arm, [APP / "Program.cs.in", APP / "Boundary.cs.in"], [], root=root)
    subprocess.run(["dotnet", work / arm / "publish/Probe.dll", "check"], check=True)


def build(work):
    build_client(work)
    subprocess.run(["go", "build", "-o", work / "active", "bench/scale/active/main.go"],
                   cwd=ROOT, check=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda arm: publish(work, arm), ARMS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    build(parser.parse_args().work.resolve())
