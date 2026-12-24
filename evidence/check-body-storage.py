"""Link the fixed upload allocation decision to the portable storage policy."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from verification.outbound import csharp

assembly = root / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
code = csharp(assembly, "body-storage")
print("HTTP library", hashlib.sha256(assembly.read_bytes()).hexdigest(), "CanMaterialize", code.hex())
if len(code) != 26 or code[13] != 0x18:
    raise ValueError("expected a 26-byte decision with ldc.i4.2")
changed = code[:13] + b"\x19" + code[14:]

with TemporaryDirectory() as directory:
    work = Path(directory)
    (work / "StorageBytes.lean").write_text(
        f"def StorageBytes.original : List Nat := {list(code)}\n"
        f"def StorageBytes.mutated : List Nat := {list(changed)}\n")
    for module in ("BodyStorage", "StorageBytes", "BodyStorageIL"):
        path = module + ".lean"
        if module != "StorageBytes":
            shutil.copy(root / "lean" / path, work)
        result = subprocess.run(["lean", "-o", module + ".olean", path], cwd=work,
                                env=dict(os.environ, LEAN_PATH=str(work)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
        print(result.stdout, end="")
