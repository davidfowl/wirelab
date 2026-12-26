"""Count reader registrations and box identities in private Release builds."""
import argparse
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
WAVES = 8
ROUNDS = 64
STAGES = ("Fill", "ReadLineBytes", "RequestLine")


def instrument(path, pooled):
    source = path.read_text()
    calls = {"Fill()": "Fill", "LineBytes()": "Line",
             "RequestLine(true)": "Head", "RequestLine(false)": "Head"}
    expected = (2, 1, 0, 0) if path.name == "Wire.cs" else (2, 2, 2, 1)
    for (call, stage), count in zip(calls.items(), expected, strict=True):
        old = f"await {call}"
        if source.count(old) != count:
            raise ValueError(f"Changed reader path {old} in {path}")
        source = source.replace(old, f"await ReaderProbe.{stage}({call})")
    if not pooled:
        lines = source.splitlines(keepends=True)
        keep = [line for line in lines if "[AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder" not in line]
        if len(lines) - len(keep) != (2 if path.name == "Wire.cs" else 1):
            raise ValueError("Changed builder selection")
        source = "".join(keep)
    path.write_text(source)


def build(work, pooled):
    work.mkdir()
    shutil.copy(ROOT / "global.json", work)
    lib = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    for path in (lib / "Server.cs", lib / "Wire.cs"):
        instrument(path, pooled)
    shutil.copy(HERE / "ReaderProbe.cs.in", lib / "Http11/ReaderProbe.cs")
    app = work / "bench/paired"
    app.mkdir(parents=True)
    shutil.copy(HERE / "Driver.cs.in", app / "Program.cs")
    shutil.copy(HERE.parents[1] / "Paired.csproj", app)
    subprocess.run(["dotnet", "build", "-c", "Release", "-p:AllowUnsafeBlocks=false",
                    f"-p:PathMap={work}=/src", "-v:q"],
                   cwd=app, check=True, timeout=180)
    return app / "bin/Release/net11.0/Paired.dll"


def schedule():
    for repeat in range(1, 5):
        for lanes, split in product((1, 8), (False, True)):
            for pooled in ((True, False) if repeat in (1, 4) else (False, True)):
                yield repeat, lanes, split, pooled


def capture(folder):
    folder.mkdir(parents=True)
    info = dict(sdk=subprocess.check_output(["dotnet", "--version"], text=True).strip(),
                system=platform.platform(), cpus=sorted(os.sched_getaffinity(0)), builds={})
    with tempfile.TemporaryDirectory() as name:
        apps = {}
        for pooled in (True, False):
            label = "pooled" if pooled else "default"
            app = apps[pooled] = build(Path(name) / label, pooled)
            info["builds"][label] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in (app, app.with_name("Http11.dll"))}
        (folder / "builds.json").write_text(json.dumps(info, indent=2) + "\n")
        with (folder / "waves.jsonl").open("x") as out:
            for repeat, lanes, split, pooled in schedule():
                result = subprocess.check_output(["dotnet", apps[pooled], str(lanes), str(int(split)),
                                                  str(ROUNDS), str(WAVES)], timeout=90, text=True)
                row = dict(repeat=repeat, pooled=pooled, **json.loads(result))
                print(json.dumps(row), file=out, flush=True)
                print(repeat, lanes, split, pooled, row["replies"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--keep", type=Path)
    group.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.keep:
        capture(args.keep)
    from .report import replay
    replay(args.keep or args.replay)
