"""Check the stock EOF bridge and pinpoint why it cannot cover the private writer."""
import argparse
import json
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


def check_stock(work, dll):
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


def check_candidate(work, dll):
    # The unchanged reader expects ldc.i4.1 followed by Start at +70.
    # The new helper takes only status, so +70 lies inside its call operand.
    data = json.loads(subprocess.check_output(["dotnet", eof_path.INSPECT, dll], timeout=60))
    outer = max(data["filters"], key=lambda clause: clause["FilterOffset"])
    base = outer["HandlerOffset"]
    rows = {r["start"]: r for r in data["rows"]}
    status, writer = rows[base + 64], rows[base + 69]
    if (status["symbol"] != "Wire+Rejection::Int32 get_Status()" or status["end"] != writer["start"]
            or writer["name"] != "call" or writer["end"] != base + 74
            or writer["symbol"] != "Wire::System.Threading.Tasks.ValueTask WriteError(Int32)"):
        raise ValueError("unexpected compiled status selection or error writer")
    try:
        eof_path.extract(dll, work / "Candidate.lean")
    except KeyError as error:
        if error.args != (base + 70,):
            raise
        print(f"Candidate stopped before Lean. Expected Start at IL_{base + 70:04x}, "
              f"inside the call to {writer['symbol']} at IL_{writer['start']:04x}.")
    else:
        raise RuntimeError("the old EOF reader unexpectedly accepted the private writer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        eof_path.INSPECT = inspector(work)
        check_stock(work, args.stock)
        check_candidate(work, args.candidate)
