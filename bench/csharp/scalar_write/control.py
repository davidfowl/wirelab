"""Use the timed DLLs for stream and loopback checks before running the scale client."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

from bench.csharp.stack_pair.control import expected
from bench.deployment.heap.check import suffix
from comparison.boundary import run as boundary
from tests.interop import server
from .build import ARMS, digest


def exercise(folder, arm, driver):
    source = folder / arm / "Http11.dll"
    dest = folder / driver / "Http11.dll"
    shutil.copyfile(source, dest)
    code, lines = 0, ["scalar checks passed"]
    if driver == "pair":
        lines = expected("stock")
    elif arm == "repeat":
        code, lines = 42, ["wrong bytes"]
    proc = subprocess.run(["dotnet", dest.with_name("Store.dll")], capture_output=True, text=True, timeout=30)
    if digest(dest) != digest(source) or proc.returncode != code or proc.stdout.splitlines() != lines:
        raise ValueError((driver, arm, proc.returncode, proc.stdout, proc.stderr))
    return dict(driver=driver, arm=arm, sha256=digest(source), exit=code, output=lines)


def check(folder):
    if not __debug__:
        raise RuntimeError("enable assertions")
    for arm in ARMS:
        for driver in (("check",) if arm == "repeat" else ("check", "pair")):
            print(json.dumps(exercise(folder, arm, driver)), flush=True)
    for arm in ARMS[:-1]:
        port = boundary.PORTS["C#"]
        with server(["dotnet", folder / arm / "Store.dll", str(port)], port):
            suffix(port)
            boundary.check_pipeline("C#", port)
            boundary.check_links("C#", port)
            boundary.check_replacement("C#", port)
            boundary.check_lengths("C#", port)
        print(arm, "passed suffix, pipelines, links, replacement and lengths", flush=True)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
