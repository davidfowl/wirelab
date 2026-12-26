"""Check the private grouped release against #233's existing listener oracles."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..run import ROOT, build
from .variants import configure


def stop(work):
    for arm in ("wave", "wave-stopFirst", "wave-falseLast"):
        binary = build(work / arm, "Wave", arm)
        print("Wave", arm, flush=True)
        command = ["dotnet", binary, arm]
        if arm != "wave-falseLast":
            subprocess.run(command, check=True, timeout=180)
            continue
        result = subprocess.run(command, capture_output=True, text=True, timeout=180)
        if (result.returncode != 2 or len(result.stdout.splitlines()) != 2
                or result.stderr.strip() != "wrong group decision at slots=2 group=1"):
            raise RuntimeError("expected refusal at the last group of two slots")
        print("Caught", result.stderr.strip())


def launch(work):
    for name, arm in (("Start", "wave"), ("Live", "wave"), ("Join", "wave"), ("Join", "wave-skip")):
        binary = build(work / (name + arm), name, arm)
        args = ["Join"] if name == "Join" else []
        print(name, arm, flush=True)
        subprocess.run(["dotnet", binary, arm, *args], check=True, timeout=180)


def listeners(work):
    # Keep the original simulator, admission probe and extra-slot control
    # untouched. All three copy the candidate library from this tree.
    shutil.copy(ROOT / "global.json", work)
    for tree in ("src/csharp", "tests/server/admission", "tests/library/csharp", "tests/server/simulation"):
        shutil.copytree(ROOT / tree, work / tree, ignore=shutil.ignore_patterns("bin", "obj", "__pycache__"))
    shutil.copy(ROOT / "tests/__init__.py", work / "tests")
    configure(work / "src/csharp", "wave", False)
    for command in (["tests/server/simulation/listener.py"],
                    ["-m", "tests.server.admission.startup.run", "--live"],
                    ["-m", "tests.server.admission.startup.control"]):
        subprocess.run([sys.executable, "-B", *command], cwd=work, check=True, timeout=600)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stop", action="store_true", help="only replay the stopFirst counterexample")
    args = cli.parse_args()
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=2) as pool:
        tasks = (stop,) if args.stop else (launch, listeners, stop)
        jobs = [pool.submit(f, Path(tmp)) for f in tasks]
        for job in jobs:
            job.result()
