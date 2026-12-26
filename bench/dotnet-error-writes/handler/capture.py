"""Run from a CPU-pinned Linux process. All builds are disposable."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from run import build, invoke, sha
from variant import prepare


def setup(work):
    prepare(work / "stock", False)
    bench = work / "stock/bench/handler"
    bench.mkdir(parents=True)
    for src in (HERE / "Program.cs", HERE.parent / "Exchange.cs", HERE.parent / "ErrorWrites.csproj"):
        shutil.copy(src, bench)
    original = build(bench)
    candidate = build(prepare(work / "utf8", True))
    private = work / "private"
    shutil.copytree(original, private)
    for ext in ("dll", "pdb"):
        shutil.copy(candidate / ("Http11." + ext), private)
    return {"stock": original / "ErrorWrites.dll", "utf8": private / "ErrorWrites.dll"}


def schedule():
    # Reverse every order. Each arm precedes each other arm four times.
    orders = (("stock", "utf8", "repeat"), ("utf8", "repeat", "stock"),
              ("repeat", "stock", "utf8"), ("repeat", "utf8", "stock"))
    for block in range(1, 9):
        order = orders[(block - 1) // 2]
        for tier in ((1, 0) if block % 2 else (0, 1)):
            for arm in (order if block % 2 else reversed(order)):
                yield block, tier, arm


def capture(out):
    keys = ("DOTNET_TieredCompilation", "DOTNET_TieredPGO", "COMPlus_TieredCompilation",
            "COMPlus_TieredPGO", "DOTNET_ReadyToRun", "COMPlus_ReadyToRun")
    if len(os.sched_getaffinity(0)) != 1 or any(key in os.environ for key in keys):
        raise ValueError("pin one CPU and clear tiering, PGO and ReadyToRun overrides")
    out.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        apps = setup(Path(tmp).resolve())
        builds = {key: {p.name: sha(p) for p in (app, app.with_name("Http11.dll"))}
                  for key, app in apps.items()}
        if (builds["stock"]["ErrorWrites.dll"] != builds["utf8"]["ErrorWrites.dll"] or
                builds["stock"]["Http11.dll"] == builds["utf8"]["Http11.dll"]):
            raise ValueError("expected a shared driver and distinct libraries")
        (out / "builds.json").write_text(json.dumps(builds, indent=2) + "\n")
        host = dict(affinity=sorted(os.sched_getaffinity(0)), processors=os.getenv("DOTNET_PROCESSOR_COUNT"),
                    system=platform.platform(), sdk=subprocess.check_output(["dotnet", "--version"], text=True).strip(),
                    runtimes=subprocess.check_output(["dotnet", "--list-runtimes"], text=True).splitlines())
        (out / "host.json").write_text(json.dumps(host, indent=2) + "\n")
        for app in apps.values():
            invoke(app, "check", check=True)
        with (out / "windows.jsonl").open("x") as f:
            for block, tier, arm in schedule():
                key = "stock" if arm == "repeat" else arm
                app = apps[key]
                env = dict(os.environ, DOTNET_TieredCompilation=str(tier))
                run = invoke(app, "sample", stdout=subprocess.PIPE, text=True, check=True, env=env)
                success, handler = map(json.loads, run.stdout.splitlines())
                row = dict(block=block, tier=tier, arm=arm, library=sha(app.with_name("Http11.dll")),
                           driver=sha(app), success=success, handler=handler)
                print(json.dumps(row), file=f, flush=True)
                print(block, tier, arm, flush=True)
        import bdn
        bdn.capture(apps, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new evidence directory")
    capture(parser.parse_args().out.resolve())
