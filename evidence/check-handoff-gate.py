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
        module = "WeakHandoffClauses" if control else "HandoffClauses"
        translate_clauses(path, work / (module + ".lean"),
                          "pub fn handoff(tunnel: bool, status: usize, closing: bool, nominated: bool, summary: usize, framed: bool) -> u8",
                          rf"(?:tunnel|closing|nominated|framed) ≡ (?:true|false)|{term} (?:≡|≤|<) {term}",
                          "def handoffSpec (tunnel : Bool) (status : Nat) (closing nominated : Bool) "
                          "(summary : Nat) (framed : Bool) (result : Nat) : Prop :=")
        compile_module(module)
        if control:
            # A successful ambiguity proof distinguishes an incomplete rule
            # from an unrelated compiler or tactic failure.
            (work / "HandoffWitness.lean").write_text("""import WeakHandoffClauses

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

    for module in ("ConnectPolicy", "ConnectGate"):
        shutil.copyfile(ROOT / "lean" / (module + ".lean"), work / (module + ".lean"))
    compile_module("ConnectPolicy", "ConnectPolicy.policy", "ConnectPolicy.owner", "ConnectPolicy.unchanged")
    exception = "    ensures { tunnel ≡ true → allow ≡ true → 200 ≤ status → status ≤ 299 → result ≡ 0 }\n"
    if source.count(exception) != 1:
        raise ValueError("Expected one CONNECT compatibility obligation")
    for control in (False, True):
        path = work / "close.rt"
        path.write_text(source.replace(exception, "") if control else source)
        translate_clauses(path, work / "CloseClauses.lean",
                          "pub fn switch_close(tunnel: bool, status: usize, closing: bool, allow: bool) -> u8",
                          rf"(?:tunnel|closing|allow) ≡ (?:true|false)|{term} (?:≡|≤|<) {term}",
                          "def closeSpec (tunnel : Bool) (status : Nat) (closing allow : Bool) "
                          "(result : Nat) : Prop :=")
        compile_module("CloseClauses")
        if control:
            (work / "CloseWitness.lean").write_text("""import CloseClauses
theorem ambiguousClose :
    closeSpec true 200 true true 0 ∧ closeSpec true 200 true true 1 := by
  simp [closeSpec]
#print axioms ambiguousClose
""")
            compile_module("CloseWitness", "ambiguousClose")
        else:
            compile_module("ConnectGate", "ConnectGate.exact", "ConnectGate.agreement",
                           "ConnectGate.composed", "ConnectGate.ownerAgreement",
                           "ConnectGate.masked", "ConnectGate.exposed")

    # Server-side controls. Removing the destination rejection permits a
    # wrong Host even if the implementation still checks the CONNECT target.
    for module in ("ServerHandoff", "ServerHandoffGate"):
        shutil.copyfile(ROOT / "lean" / (module + ".lean"), work / (module + ".lean"))
    compile_module("ServerHandoff", "ServerHandoff.owner")
    negative = "    ensures { tunnel ≡ true → destination ≡ false → result ≡ 0 }\n"
    if source.count(negative) != 1:
        raise ValueError("Expected one CONNECT destination obligation")
    for control in (False, True):
        path = work / "server.rt"
        path.write_text(source.replace(negative, "") if control else source)
        translate_clauses(path, work / "ServerHandoffClauses.lean",
                          "pub fn server_handoff(tunnel: bool, get: bool, closing: bool, expect: bool, "
                          "payload: bool, destination: bool, nominated: bool, offered: bool) -> u8",
                          r"(?:tunnel|get|closing|expect|payload|destination|nominated|offered) ≡ "
                          r"(?:true|false)|result ≡ [01]",
                          "def serverHandoffSpec (tunnel get closing expect payload destination nominated offered "
                          ": Bool) (result : Nat) : Prop :=")
        compile_module("ServerHandoffClauses")
        if control:
            (work / "ServerWitness.lean").write_text("""import ServerHandoffClauses

theorem wrongHost :
    serverHandoffSpec true false false false false false false false 0 ∧
    serverHandoffSpec true false false false false false false false 1 := by
  simp [serverHandoffSpec]

#print axioms wrongHost
""")
            compile_module("ServerWitness", "wrongHost")
            print("Lean proved both answers are permitted for a mismatched CONNECT Host")
        else:
            compile_module("ServerHandoffGate", "ServerHandoffGate.exact", "ServerHandoffGate.agreement")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        check(Path(work))
