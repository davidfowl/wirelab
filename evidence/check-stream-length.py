"""Check a .NET 11 debit method and a changed equality branch against the portable contract."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from verification.outbound import csharp

assembly = root / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
code = csharp(assembly, "stream-length")
print("HTTP library", hashlib.sha256(assembly.read_bytes()).hexdigest(), "Debit", code.hex())
if code[2] != 0x30:
    raise ValueError("expected bgt.s")


def lean(work, name, reject=False):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), capture_output=True, text=True, timeout=60)
    if reject:
        if (result.returncode != 1 or "decode StreamDebitBytes.cil = some true" not in result.stdout
                or not any("'StreamLengthIL.refines'" in line and "sorryAx" in line
                           for line in result.stdout.splitlines())):
            raise RuntimeError(result.stdout + result.stderr)
        print("Lean rejected a branch that excludes an exact final write")
    elif result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout + result.stderr)
    else:
        print(result.stdout, end="")


with TemporaryDirectory() as directory:
    work = Path(directory)
    for name in ("StreamLength.lean", "StreamLengthIL.lean"):
        shutil.copy(root / "lean" / name, work)
    lean(work, "StreamLength")
    for data in (code, code[:2] + b"\x2f" + code[3:]):
        (work / "StreamDebitBytes.lean").write_text(f"def StreamDebitBytes.cil : List Nat := {list(data)}\n")
        lean(work, "StreamDebitBytes")
        lean(work, "StreamLengthIL", reject=data != code)
