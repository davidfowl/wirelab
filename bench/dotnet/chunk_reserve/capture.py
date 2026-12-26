"""Compare one production build with a private copy of the former writer."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from bench.csharp.held_chunks.run import revert

DRIVER = "Http11.Benchmarks.dll"
LIBRARY = "Http11.dll"
BDN = ("stock", "aligned", "aligned", "stock")


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def build(path, work):
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", "--disable-build-servers",
                    "-p:NuGetAudit=false", f"-p:PathMap={work}=/src"], cwd=path, check=True, timeout=240)
    return path / "bin/Release/net11.0"


def prepare(work):
    shutil.copy(ROOT / "global.json", work)
    project = work / "bench/dotnet"
    project.mkdir(parents=True)
    (work / "bench/csharp").mkdir()
    shutil.copy(ROOT / "bench/csharp/Exchange.cs", work / "bench/csharp")
    shutil.copy(HERE.parent / "Http11.Benchmarks.csproj", project)
    shutil.copy(HERE / "Program.cs.in", project / "Program.cs")
    lib = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    output = build(project, work)
    apps = {}
    for arm in ("aligned", "stock"):
        dest = work / arm
        shutil.copytree(output, dest)
        if arm == "stock":
            revert(lib)
            prior = build(lib / "Http11", work)
            for name in (LIBRARY, "Http11.pdb"):
                shutil.copy(prior / name, dest)
        apps[arm] = dest
    if digest(apps["stock"] / LIBRARY) == digest(apps["aligned"] / LIBRARY):
        raise ValueError("expected different writers")
    return apps


def invoke(app, *args, tiered):
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="2", DOTNET_TieredCompilation=str(int(tiered)))
    return subprocess.run(["dotnet", DRIVER, *args], cwd=app, env=env, check=True,
                          text=True, stdout=subprocess.PIPE, timeout=360).stdout


def schedule():
    # As in #183, cross both pair orders with both within-pair orders.
    for i in range(8):
        same = ["same1", "same2"]
        trial = ["stock", "aligned"]
        if i & 1:
            trial.reverse()
        if i & 2:
            same.reverse()
        for arm in (same + trial if i < 4 else trial + same):
            yield i + 1, arm


def capture(work, out):
    apps = prepare(work)
    for arm, app in apps.items():
        print(arm, invoke(app, "check", tiered=True), flush=True)
    if out is None:
        return
    cpu, = os.sched_getaffinity(0)
    out.mkdir()
    hashes = {arm: {name: digest(app / name) for name in (DRIVER, LIBRARY)} for arm, app in apps.items()}
    info = dict(cpu=cpu, system=platform.platform(), builds=hashes,
                sdk=subprocess.check_output(["dotnet", "--version"], text=True).strip())
    (out / "builds.json").write_text(json.dumps(info, indent=2) + "\n")
    with (out / "process.jsonl").open("x") as log:
        for block, arm in schedule():
            name = "stock" if arm.startswith("same") else arm
            app = apps[name]
            samples = list(map(json.loads, invoke(app, "sample", tiered=False).splitlines()))
            print(json.dumps(dict(block=block, arm=arm, library=digest(app / LIBRARY), samples=samples)),
                  file=log, flush=True)
            print(block, arm, flush=True)
    for n, arm in enumerate(BDN, 1):
        print("BenchmarkDotNet", n, arm, flush=True)
        artifacts = work / f"results-{n}"
        output = invoke(apps[arm], "--filter", "*ChunkReserveBenchmarks*", "--inProcess",
                        "--warmupCount", "3", "--iterationCount", "5", "--iterationTime", "150",
                        "--exporters", "json", "--artifacts", str(artifacts), tiered=True)
        files = list((artifacts / "results").glob("*-report-full-compressed.json"))
        if len(files) != 1 or len(json.loads(files[0].read_text())["Benchmarks"]) != 6:
            raise ValueError(output[-3000:])
        shutil.copy(files[0], out / f"{n}-{arm}.json")


if __name__ == "__main__":
    arg, = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        capture(Path(tmp).resolve(), None if arg == "--check" else Path(arg).resolve())
