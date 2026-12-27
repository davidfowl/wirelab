"""Run any test command against C# programs built with Native AOT (#295).

    python -m tests.library.native COMMAND...

This publishes the example, the store and the test program, then puts a `dotnet`
in front of the real one. It starts the native program instead of `X.dll`, so
the tests need no change. Everything else goes to the real `dotnet`."""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PROJECTS = {"Example.dll": "examples/csharp", "Store.dll": "comparison/boundary/csharp", "Checks.dll": "tests/library/csharp"}
SHIM = """#!/usr/bin/env python3
import os, sys
name = os.path.basename(sys.argv[1]) if len(sys.argv) > 1 else ""
native = os.path.join({folder!r}, name, name.removesuffix(".dll"))
if name.endswith(".dll") and os.path.exists(native):
    with open({log!r}, "a") as log:
        log.write(name + "\\n")
    os.execv(native, [native, *sys.argv[2:]])
os.execv({dotnet!r}, ["dotnet", *sys.argv[1:]])
"""


def publish(folder, dotnet):
    for name, project in PROJECTS.items():
        # Its own folder, so that the ordinary build stays as it is.
        built = subprocess.run([dotnet, "publish", ROOT / project, "-c", "Release", "-r", "linux-x64", "-p:PublishAot=true",
                                # A check counts buffers through .NET's own events, which AOT leaves out by default.
                                "-p:EventSourceSupport=true",
                                "--artifacts-path", folder / "artifacts", "--disable-build-servers", "-o", folder / name],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert built.returncode == 0, built.stdout[-4000:]


def main(command):
    dotnet = shutil.which("dotnet")
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        publish(folder, dotnet)
        shim, log = folder / "bin/dotnet", folder / "log"
        shim.parent.mkdir()
        shim.write_text(SHIM.format(folder=work, log=str(log), dotnet=dotnet))
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
        result = subprocess.run(command, env=os.environ | {"PATH": f"{shim.parent}:{os.environ['PATH']}"}).returncode
        # A run that never started one of them would say nothing.
        assert log.exists(), "no native program was started"
        print(f"native programs started {len(log.read_text().splitlines())} times")
        return result


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
