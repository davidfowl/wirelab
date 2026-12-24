"""Relate the Release reader's observed search set and CIL line table to the grammar."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.buffered_line import translate

BIN = "bin/Release/net11.0"
INSPECT = ROOT / "verification/inspect" / BIN / "Inspect.dll"


def compile_module(work, name, *, reject=None):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                            cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if reject:
        if result.returncode != 1 or not any(reject in line and "sorryAx" in line
                                            for line in result.stdout.splitlines()):
            raise RuntimeError(result.stdout[:2000])
        print("Rejected", reject)
    else:
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout[:3000])
        print(result.stdout, end="")


def write_inputs(work, data, body):
    code, token = (list(bytes.fromhex(data[k])) for k in ("code", "token"))
    if len(data["cells"]) != 512 or len(data["stops"]) != 256:
        raise ValueError("Incomplete line table or search set")
    (work / "LineBytes.lean").write_text(f"""namespace LineBytes
def code : List Nat := {code}
def token : List Nat := {token}
def cells : List Nat := {data['cells']}
end LineBytes
""")
    (work / "SearchBytes.lean").write_text(
        f"def SearchBytes.stops : List Bool := {json.dumps(data['stops'])}\n"
        f"abbrev SearchBytes.fits (n cap : Nat) := n {translate(body)} cap\n")


def main():
    for project in ("verification/inspect", "src/csharp/Http11", "src/csharp"):
        subprocess.run(["dotnet", "build", project, "-c", "Release"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("Policy", "Selector", "StrictLine", "StrictLineIL", "BufferedLine"):
            shutil.copy(ROOT / "lean" / (name + ".lean"), work)
        for name in ("Policy", "Selector", "StrictLine"):
            compile_module(work, name)
        for target in ("Http11/Http11.dll", "Direct.dll"):
            dll = Path(target)
            assembly = ROOT / "src/csharp" / dll.parent / BIN / dll.name
            data = json.loads(subprocess.check_output(["dotnet", INSPECT, "buffered-line", assembly]))
            body = json.loads(subprocess.check_output(["dotnet", INSPECT, "buffered-body", assembly]))
            print(target, data["cases"], "buffer checks and", data["reads"], "reader checks")
            write_inputs(work, data, body)
            for name in ("LineBytes", "StrictLineIL", "SearchBytes", "BufferedLine"):
                compile_module(work, name)

        # Use the actual branch decoder on an isolated bgt.s → bge.s change.
        # With a strict limit even an empty chunk delimiter misses at cap zero.
        changed = bytearray.fromhex(body["bytes"])
        if changed[18] != 0x30:
            raise ValueError("Expected bgt.s at the cap guard")
        changed[18] = 0x2f
        altered = dict(body, bytes=changed.hex(), rows=[
            dict(row, name="bge.s") if row["start"] == 18 else row for row in body["rows"]])
        write_inputs(work, data, altered)
        compile_module(work, "SearchBytes")
        compile_module(work, "BufferedLine", reject="BufferedLine.hit")

        # An early bare LF would disappear inside a buffered line if the
        # search stopped only at CR. Keep the scalar table unchanged.
        data["stops"][10] = False
        write_inputs(work, data, body)
        compile_module(work, "SearchBytes")
        compile_module(work, "BufferedLine", reject="BufferedLine.observed")


if __name__ == "__main__":
    main()
