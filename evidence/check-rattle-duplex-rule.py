"""Check Rattle's duplex completion contract against the common Lean rule.

The contract text comes from src/rattle/outbound/src/lib.rt. The native
build proves the function meets it. Lean compares it with DuplexResponse.
Removing the clause for a producer that failed must fail the comparison."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.outbound import translate_clauses

SIGNATURE = "pub fn duplex_end(complete: bool, reads: bool, writes: bool, produced: bool) -> u8"
UNREAD = "    ensures { complete ≡ false → result ≡ 0 }\n"
FAILED = "    ensures { produced ≡ false → result ≡ 0 }\n"
CLAIMS = ["decided", "linked", "terminal", "escapes", "premature"]


def lean(work, name):
    return subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work, text=True,
                          env=dict(os.environ, LEAN_PATH=str(work)), stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=300)


def compare(work, contract):
    """Returns the exit code of the comparison and the claims proved without sorry."""
    if contract.count(UNREAD) != 1:
        raise ValueError("Expected one clause for an unread upload")
    parts = []
    for name, text in (("finishSpec", contract), ("weakSpec", contract.replace(UNREAD, ""))):
        (work / "contract.rt").write_text(text)
        translate_clauses(work / "contract.rt", work / "part.lean", SIGNATURE,
                          r"(?:complete|reads|writes|produced) ≡ (?:true|false)|result ≡ [01]",
                          f"def {name} (complete reads writes produced : Bool) (result : Nat) : Prop :=")
        parts.append((work / "part.lean").read_text())
    (work / "RattleDuplexInputs.lean").write_text("\n".join(parts))
    for name in ("DuplexResponse", "RattleDuplexInputs"):
        result = lean(work, name)
        if result.returncode:
            raise RuntimeError(result.stdout)
    result = lean(work, "RattleDuplex")
    proved = [name for name, axioms in re.findall(
        r"'RattleDuplex\.(\w+)' (depends on axioms: \[.*?\]|does not depend on any axioms)", result.stdout, re.S)
        if "sorryAx" not in axioms]
    return result.returncode, proved, result.stdout


with TemporaryDirectory() as folder:
    work = Path(folder)
    for name in ("DuplexResponse", "RattleDuplex"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)
    source = (ROOT / "src/rattle/outbound/src/lib.rt").read_text()
    code, proved, output = compare(work, source)
    if code or proved != CLAIMS:
        raise RuntimeError(output)
    print(output, end="")
    if source.count(FAILED) != 1:
        raise ValueError("Expected one clause for a failed producer")
    code, proved, output = compare(work, source.replace(FAILED, ""))
    if code != 1 or "decided" in proved:
        raise RuntimeError(output)
    print("Lean rejected the contract without the failed producer clause")
