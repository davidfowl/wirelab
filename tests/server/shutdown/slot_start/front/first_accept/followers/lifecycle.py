"""Run the parent launch, stack and listener controls against the deferred build."""
import argparse
from pathlib import Path
import sys
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ....run import ROOT
from ... import check
from .. import stack
from . import variant


def controls(work):
    shutil.copy(ROOT / "Directory.Build.props", work)
    binary = stack.build(work)
    for arm in ("yield", "skip"):
        for operation in ("accept", "retry"):
            for mode in ("ordinary", "graceful"):
                subprocess.run(["dotnet", binary, arm, operation, mode], check=True, timeout=30)


def listeners(work):
    shutil.copy(ROOT / "Directory.Build.props", work)
    try:
        check.listeners(work, "first")
    except subprocess.CalledProcessError as error:
        if error.cmd[2:] != ["tests/server/simulation/listener.py"]:
            raise
        # Keep the simulator failure. Exercise the two remaining loopback
        # controls on the same copy even when the scripted scheduler fails.
        for suffix, args in (("run", ["--live"]), ("control", [])):
            command = [sys.executable, "-B", "-m", "tests.server.admission.startup." + suffix]
            subprocess.run(command + args, cwd=work, check=True, timeout=600)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listeners-only", action="store_true")
    parser.add_argument("--captured", action="store_true", help="also resume on the captured context")
    args = parser.parse_args()
    if args.captured:
        variant.YIELD = "await Task.CompletedTask.ConfigureAwait(" \
            "ConfigureAwaitOptions.ForceYielding | ConfigureAwaitOptions.ContinueOnCapturedContext);"
    with variant.candidate():
        if not args.listeners_only:
            with TemporaryDirectory() as tmp:
                controls(Path(tmp))
            with TemporaryDirectory() as tmp:
                check.launch(Path(tmp), "first")
        with TemporaryDirectory() as tmp:
            listeners(Path(tmp))
