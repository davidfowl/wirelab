"""Use the pinned ProbeStream response checks against the public connection API."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..edit import PIN, edit

ARMS = ("stock", "scratch")


def build(root):
    source = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                      "src/csharp", "bench/csharp/AllocationProbe.csproj",
                                      "bench/csharp/Exchange.cs"])
    for arm in ARMS:
        with TemporaryDirectory() as temp:
            tree = Path(temp)
            subprocess.run(["tar", "-x"], cwd=tree, input=source, check=True)
            if arm == "scratch":
                edit(tree)
            project = tree / "bench/csharp"
            shutil.copy(Path(__file__).with_name("Lines.cs.in"), project / "Program.cs")
            subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                            "-v:q", "-o", root / arm], cwd=project, check=True)


def launch(root, arm, mode):
    return subprocess.check_output(["dotnet", root / arm / "AllocationProbe.dll", mode], text=True,
                                   env=dict(os.environ, DOTNET_TieredCompilation="0"))


def check(root):
    for arm in ARMS:
        launch(root, arm, "check")
        print(arm, "checked all 8191 widths in three placements")


def capture(root):
    print("order,arm,cut,width,requests,reads,allocated_bytes,cpu_ticks")
    for mode, order in (("forward", ARMS), ("reverse", reversed(ARMS))):
        for arm in order:
            for line in launch(root, arm, mode).splitlines():
                print(mode, arm, line, sep=",")


if __name__ == "__main__":
    {"build": build, "check": check, "capture": capture}[sys.argv[1]](Path(sys.argv[2]).resolve())
