"""Tie normal server completion to the Release decision and replay a changed build."""
from pathlib import Path
import hashlib
import os
from runpy import run_path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance.request_body import Case, observe
from verification.outbound import csharp

OUT = Path("tests/library/csharp/bin/Release/net11.0")


def compile_lean(work, module, reject=False):
    result = subprocess.run(["lean", "-o", module + ".olean", module + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if reject:
        if (result.returncode != 1 or "'RequestEndIL.linked' depends on axioms: [propext, sorryAx, Quot.sound]" not in result.stdout
                or "tactic 'decide' proved that the proposition" not in result.stdout
                or result.stdout.count("error:") != 1):
            raise RuntimeError(result.stdout)
        print("Lean rejected the inverted completion decision")
    elif result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout)
    else:
        print(result.stdout, end="")


def check(work, project, mutant=False):
    lib = project / OUT / "Http11.dll"
    code = csharp(lib, "request-close")
    print(lib.name, hashlib.sha256(lib.read_bytes()).hexdigest(), "CloseAfterRequest", code.hex())
    if mutant and code != bytes([2, 3, 96, 42]):
        raise ValueError("Expected a recognized inverted gate")
    (work / "RequestEndBytes.lean").write_text(f"def RequestEndBytes.cil : List Nat := {list(code)}\n")
    compile_lean(work, "RequestEndBytes")
    compile_lean(work, "RequestEndIL", mutant)
    try:
        observe(["dotnet", str(project / OUT / "Checks.dll"), "--request-body"], Case("stop", False, False))
    except ValueError as error:
        if not mutant or "Incorrect close indication" not in str(error):
            raise
        print("Observer rejected reuse after one of three declared bytes")
    else:
        if mutant:
            raise RuntimeError("Observer missed the modified decision")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        work = Path(folder)
        for file in ("RequestEnd.lean", "RequestEndIL.lean"):
            shutil.copy(ROOT / "lean" / file, work)
        compile_lean(work, "RequestEnd")
        check(work, ROOT)
        build = run_path(str(ROOT / "evidence/check-client-boundary.py"))
        other = work / "other"
        build["copy_client"](other)
        source = other / "src/csharp/Application.cs"
        original = source.read_text()
        if original.count("closing || !complete") != 1:
            raise ValueError("Expected one request close decision")
        source.write_text(original.replace("closing || !complete", "closing || complete"))
        build["build"](other, "tests/library/csharp")
        check(work, other, True)
