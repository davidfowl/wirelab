"""Check the shipping EOF bridge and reject the pre-#176 writer at extraction."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from verification import eof_path


def inspector(work):
    shutil.copy(ROOT / "global.json", work)
    project = work / "inspect"
    shutil.copytree(ROOT / "verification/inspect", project, ignore=shutil.ignore_patterns("bin", "obj"))
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=180)
    return project / "bin/Release/net11.0/Inspect.dll"


def check_utf8(work, dll):
    eof_path.extract(dll, work / "EOFBytes.lean")
    for module in ("Chunks", "Writes", "ChunkStream", "EOFBytes", "EOFIL"):
        if module != "EOFBytes":
            shutil.copy(ROOT / "lean" / f"{module}.lean", work)
        run = subprocess.run(["lean", "-o", f"{module}.olean", f"{module}.lean"], cwd=work,
                             env=dict(os.environ, LEAN_PATH=str(work)), text=True, timeout=180,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if run.returncode or "sorry" in run.stdout:
            raise RuntimeError(run.stdout)
        if module == "EOFIL":
            print(run.stdout, end="")


def reject_stock(work, dll):
    try:
        eof_path.extract(dll, work / "Stock.lean")
    except ValueError as error:
        if str(error) != "expected one WriteError call":
            raise
        print("Rejected the historical string writer before Lean:", error)
    else:
        raise RuntimeError("the EOF reader accepted the historical string writer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("utf8", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        eof_path.INSPECT = inspector(work)
        check_utf8(work, args.utf8)
        reject_stock(work, args.stock)
