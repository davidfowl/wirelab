"""Bind the source window to .NET 11 IL and rebuild with a larger EOF probe."""
import hashlib
import os
from pathlib import Path
import re
from runpy import run_path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.outbound import csharp

OUT = Path("tests/library/csharp/bin/Release/net11.0")


def compile_module(work, name, reject=False):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if reject:
        failed = re.findall(r"'([\w.]+)' depends on axioms: \[.*?sorryAx", result.stdout)
        if (result.returncode != 1 or failed != ["SourceReadIL.linked"] or
                "decode SourceBytes.cil = some probe ∧ probe = 1" not in result.stdout):
            raise RuntimeError(result.stdout)
        print("Lean rejected the rebuilt window at SourceReadIL.linked")
    elif result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout)
    else:
        print(result.stdout, end="")


def observe(project, count):
    library = project / OUT / "Http11.dll"
    code = csharp(library, "source-window")
    print("Http11.dll", hashlib.sha256(library.read_bytes()).hexdigest(), "SourceWindow", code.hex())
    result = subprocess.run(["dotnet", project / OUT / "Checks.dll", "--source-probe"],
                            capture_output=True, text=True, timeout=30)
    if (result.returncode != int(count != 3) or
            result.stdout.strip() != f"Rejected after one chunk, retired, source consumed {count}"):
        raise RuntimeError(result.stdout + result.stderr)
    print(result.stdout, end="")
    return code


def check(work):
    for name in ("SourceRead", "SourceReadIL"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)
    compile_module(work, "SourceRead")

    def link(code, reject=False):
        (work / "SourceBytes.lean").write_text(f"def SourceBytes.cil : List Nat := {list(code)}\n")
        compile_module(work, "SourceBytes")
        compile_module(work, "SourceReadIL", reject)

    original = observe(ROOT, 3)
    link(original)
    build = run_path(str(ROOT / "evidence/check-client-boundary.py"))
    other = work / "other"
    build["copy_client"](other)
    source = other / "src/csharp/ClientUpload.cs"
    text = source.read_text()
    site = "chunked && remaining == 0 ? 1 :"
    if text.count(site) != 1:
        raise ValueError("Expected one EOF probe")
    source.write_text(text.replace(site, site.replace("? 1", "? 2")))
    build["build"](other, "tests/library/csharp")
    changed = observe(other, 4)
    if changed != original[:-2] + bytes([0x18, 0x2a]):
        raise RuntimeError("Expected only a changed probe width")
    link(changed, reject=True)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
