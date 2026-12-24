"""Compare the native Rattle switch contract to the portable Lean rule."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.outbound import translate_clauses


def check(work):
    def compile_module(name, *claims):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                                env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
        for claim in claims:
            match = re.search(rf"'{re.escape(claim)}' depends on axioms: \[(.*?)\]", result.stdout, re.S)
            if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
                raise RuntimeError("Unexpected assumptions for " + claim + "\n" + result.stdout)
        print(result.stdout, end="")

    for module in ("Handoff", "Relay", "Upgrade", "HandoffDecision", "HandoffGate"):
        shutil.copyfile(ROOT / "lean" / (module + ".lean"), work / (module + ".lean"))
        if module != "HandoffGate":
            compile_module(module)

    source = (ROOT / "src/rattle/outbound/src/lib.rt").read_text()
    positive = ("    ensures { tunnel ≡ false → closing ≡ false → status ≡ 101 → "
                "nominated ≡ true → summary ≡ 1 → framed ≡ false → result ≡ 1 }\n")
    if source.count(positive) != 1:
        raise ValueError("Expected one positive Upgrade obligation")
    for control in (False, True):
        path = work / "handoff.rt"
        path.write_text(source.replace(positive, "") if control else source)
        term = r"(?:result|status|summary|[0-9]+)"
        translate_clauses(path, work / "HandoffClauses.lean",
                          "pub fn handoff(tunnel: bool, status: usize, closing: bool, nominated: bool, summary: usize, framed: bool) -> u8",
                          rf"(?:tunnel|closing|nominated|framed) ≡ (?:true|false)|{term} (?:≡|≤|<) {term}",
                          "def handoffSpec (tunnel : Bool) (status : Nat) (closing nominated : Bool) "
                          "(summary : Nat) (framed : Bool) (result : Nat) : Prop :=")
        compile_module("HandoffClauses")
        if control:
            # A successful ambiguity proof distinguishes an incomplete rule
            # from an unrelated compiler or tactic failure.
            (work / "HandoffWitness.lean").write_text("""import HandoffClauses

theorem bothAnswers :
    handoffSpec false 101 false true 1 false 0 ∧
    handoffSpec false 101 false true 1 false 1 := by
  simp [handoffSpec]

#print axioms bothAnswers
""")
            compile_module("HandoffWitness", "bothAnswers")
            print("Lean proved that the weakened contract permits both outcomes for one 101")
        else:
            compile_module("HandoffGate", "HandoffGate.exact", "HandoffGate.agreement")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        check(Path(work))
