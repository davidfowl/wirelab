"""Exercise both measured assemblies and two shortened-vector variants."""
from pathlib import Path
import shutil
import subprocess
import sys

from .build import MODES, digest


def expected(mode):
    stock = mode == "stock"
    size, held = (144, 200) if stock else (136, 136)
    replies = [f"body {n} held {held}" for n in (65536, 65536, 6291456)]
    if mode == "shift":
        replies = ["wrong body"]
    return [f"writer {size} array 56", *replies]


def check(root):
    for mode in MODES:
        path = root / mode / "Http11.dll"
        target = root / "check/Http11.dll"
        shutil.copy(path, target)
        result = subprocess.run(["dotnet", root / "check/Store.dll"], capture_output=True,
                                text=True, timeout=25)
        print(mode, result.returncode, result.stdout.strip().replace("\n", ", "))
        if digest(path) != digest(target) or result.returncode != (42 if mode == "shift" else 0):
            raise ValueError(result.stderr)
        if result.stdout.splitlines() != expected(mode):
            raise ValueError("wrong outcome")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
