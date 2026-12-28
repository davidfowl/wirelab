"""Use one peer binary and the same server DLLs as the after-fields comparison."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from shutil import copyfile, copytree
import subprocess
import sys
from unittest.mock import patch

from ...fragment import run as fragment


def build(root, native):
    def library(arm):
        return native / arm / "jit/Http11.dll"

    project = Path(__file__).with_name("AllocationProbe.csproj")
    subprocess.run(["dotnet", "build", project, "-c", "Release", "--disable-build-servers", "-v:q",
                    f"-p:Library={library('stock')}", "--artifacts-path", root / "obj",
                    "-o", root / "stock"], check=True)
    if (root / "stock/Http11.dll").read_bytes() != library("stock").read_bytes():
        raise ValueError("stock input changed")
    for arm in ("step", "repeat"):
        copytree(root / "stock", root / arm)
    copyfile(library("scratch"), root / "step/Http11.dll")
    (root / "builds.sha256").write_text(fragment.manifest(root))
    fragment.check(root, live=True)
    for arm in ("stock", "step"):
        subprocess.run(["dotnet", root / arm / "AllocationProbe.dll", "check"], check=True)


if __name__ == "__main__":
    command, root = sys.argv[1], Path(sys.argv[2]).resolve()
    if command == "build":
        build(root, Path(sys.argv[3]).resolve())
    elif command in ("capture", "report"):
        with patch.object(fragment.probe, "MODES", dict(inline=0, body=1, write=1, both=2)):
            if command == "report":
                # Keep the original count and schedule checks, relabel the unit.
                with redirect_stdout(StringIO()) as summary:
                    fragment.run(command, root)
                print(summary.getvalue().replace("/GET", "/POST"), end="")
            else:
                fragment.run(command, root)
    else:
        raise ValueError(command)
