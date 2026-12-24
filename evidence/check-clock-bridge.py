"""Check the native postconditions against the event model and remove one obligation."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.clock_contract import translate


def run(work, module, *, reject=False):
    proc = subprocess.run(["lean", "-o", module + ".olean", module + ".lean"], cwd=work,
                          env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                          capture_output=True, timeout=90)
    if reject:
        if proc.returncode != 1 or "'ClockBridge.unique' depends on axioms: [sorryAx]" not in proc.stdout:
            raise RuntimeError(proc.stdout + proc.stderr)
        return
    if proc.returncode or "sorryAx" in proc.stdout:
        raise RuntimeError(proc.stdout + proc.stderr)
    print(proc.stdout, end="")


def check(work):
    source = ROOT / "src/rattle/clock/src/lib.rt"
    for path in [source, ROOT / "verification/clock_contract.py",
                 ROOT / "lean/PhaseClock.lean", ROOT / "lean/ClockBridge.lean"]:
        print(path.relative_to(ROOT), sha256(path.read_bytes()).hexdigest())
        if path.suffix == ".lean":
            shutil.copy(path, work)
    run(work, "PhaseClock")
    spec = work / "ClockSpec.lean"
    spec.write_text(translate(source.read_text()))
    run(work, "ClockSpec")
    run(work, "ClockBridge")
    # Remove the positive-time rule. A premature timeout now satisfies the contract.
    clause = "    ensures { elapsed < limit → result ≡ limit - elapsed }\n"
    if source.read_text().count(clause) != 1:
        raise ValueError(clause)
    spec.write_text(translate(source.read_text().replace(clause, "")))
    run(work, "ClockSpec")
    run(work, "ClockBridge", reject=True)
    (work / "Gap.lean").write_text("""import ClockSpec
theorem premature : clockSpec 10 4 0 ∧ clockSpec 10 4 6 := by simp [clockSpec]
#print axioms premature
""")
    run(work, "Gap")
    print("Without the live-budget clause both 0 and 6 satisfy the contract after 4 of 10 units.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
