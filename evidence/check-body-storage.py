"""Link the fixed upload allocation decision to the portable storage policy."""
import argparse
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

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--assembly", type=Path,
                    default=root / "tests/library/csharp/bin/Release/net11.0/Http11.dll")
parser.add_argument("--boundary", choices=("stock", "plus", "skip"), default="stock",
                    help="allocation expectations for private caller controls")
args = parser.parse_args()
assembly = args.assembly.resolve(strict=True)
caller = root / "tests/server/admission/grow_call"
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

    def prove(module):
        path = module + ".lean"
        if module not in ("StorageBytes", "GrowBytes"):
            source = caller if module in ("Grow", "DecodeGrow") else root / "lean"
            shutil.copy(source / path, work)
        result = subprocess.run(["lean", "-o", module + ".olean", path], cwd=work,
                                env=dict(os.environ, LEAN_PATH=str(work)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
        print(result.stdout, end="")
        return result.stdout

    for name in ("BodyStorage", "StorageBytes", "BodyStorageIL"):
        prove(name)

    subprocess.run(["dotnet", "build", caller, "-c", "Release", "-v:q"], check=True, timeout=180)
    inspector = caller / "bin/Release/net11.0/Growth.dll"
    output = subprocess.check_output(["dotnet", inspector, assembly, args.boundary],
                                     text=True, timeout=60).splitlines()
    for line in output[:-1]:
        print(line)
    prefix = bytes.fromhex(output[-1])
    print("Normalized Grow prefix", prefix.hex())
    (work / "GrowBytes.lean").write_text(f"def GrowBytes.original : List Nat := {list(prefix)}\n")
    prove("GrowBytes")
    verdict = prove("DecodeGrow").strip()
    if verdict == '"Grow rejected"':
        sys.exit(1)
    if verdict != '"Grow accepted"':
        raise ValueError(f"Unexpected caller verdict: {verdict}")
    prove("Grow")
