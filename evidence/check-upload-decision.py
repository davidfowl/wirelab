"""Check the concurrent upload policy against the three public client decisions."""
from pathlib import Path
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.blood_grant import compare, definitions, number
from verification.outbound import csharp, translate_clauses


def check_call(modules, call, caller):
    sites = [body for text in modules.values() for body in re.findall(
        r"^define [^\n]*@blood\$wire_wire\." + caller + r"_[a-f0-9]+\$[^\n]*\n.*?^}", text, re.M | re.S)
        if call in body]
    if not sites or any(body.count(call) != 1 for body in sites):
        raise ValueError(f"missing or ambiguous {call} in {caller}")


def extract(modules):
    symbol, copies = definitions(modules, "stop_upload")
    bound = number(copies[0], r"icmp uge i64 %r_2, (\d+)")
    for body in copies:
        compare("stop_upload", body, {"LIMIT": bound})
    call = f"call fastcc i1 @blood$wire_wire.stop_upload${symbol}("
    for caller in ("client_reply", "client_exchange"):
        check_call(modules, call, caller)
    return bound


def verify(work, code, gate, modules):
    def lean(name, reject=None):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                                cwd=work, env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
        if reject:
            broken = re.findall(r"'(?:UploadDecision|ContinueDecision)\.(\w+)' depends on axioms: \[.*?sorryAx", result.stdout)
            if result.returncode != 1 or broken != [reject]:
                raise RuntimeError(result.stdout[:2000])
            print("Lean rejected the control at", reject)
        elif result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout[:2000])
        else:
            print(result.stdout, end="")

    for name in ("Outstanding", "ClientReuse", "Duplex", "UploadPolicy", "Expect", "ContinueWait",
                 "UploadDecision", "ContinueDecision"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)
        if not name.endswith("Decision"):
            lean(name)

    source = ROOT / "src/rattle/outbound/src/lib.rt"
    contract = work / "contract.rt"
    data = work / "UploadBytes.lean"

    def check(spec, cil, ir, reject=None):
        contract.write_text(spec)
        translate_clauses(contract, data,
                          "pub fn stop_upload(status: usize, writing: bool) -> u8",
                          r"writing ≡ (?:true|false)|(?:status|result|[0-9]+) (?:≡|≤|<) (?:status|[0-9]+)",
                          "def uploadSpec (status : Nat) (writing : Bool) (result : Nat) : Prop :=")
        with data.open("a") as out:
            print(f"def UploadBytes.cil : List Nat := {list(cil)}", file=out)
            print(f"def UploadBytes.limit : Nat := {extract(ir)}", file=out)
        lean("UploadBytes")
        lean("UploadDecision", reject)

    spec = source.read_text()
    check(spec, code, modules)
    # Remove the positive obligation. A never-stop writer now satisfies
    # the native clauses. The independent class specification must reject it.
    clause = "    ensures { writing ≡ true → 400 ≤ status → result ≡ 1 }\n"
    check(spec.replace(clause, ""), code, modules, "rattleAgreement")
    if code[5:9] != (400).to_bytes(4, "little"):
        raise ValueError("unexpected CIL cutoff")
    check(spec, code[:5] + (401).to_bytes(4, "little") + code[9:], modules, "cilAgreement")
    changed = {p: text.replace("icmp uge i64 %r_2, 400", "icmp uge i64 %r_2, 200")
               for p, text in modules.items()}
    check(spec, code, changed, "bloodAgreement")

    def check_gate(spec, cil, ir, reject=None):
        contract.write_text(spec)
        data = work / "ContinueBytes.lean"
        translate_clauses(contract, data,
                          "pub fn continue_action(status: usize, remaining: usize) -> u8",
                          r"(?:status|remaining|result|[0-9]+) (?:≡|≤|<) (?:status|remaining|[0-9]+)",
                          "def continueSpec (status remaining result : Nat) : Prop :=")
        symbol, copies = definitions(ir, "continue_action")
        grant = number(copies[0], r"icmp eq i64 %r_28, (\d+)")
        final = number(copies[0], r"icmp uge i64 %r_16, (\d+)")
        for body in copies:
            compare("continue_action", body, {"GRANT": grant, "FINAL": final})
        check_call(ir, f"call fastcc i8 @blood$wire_wire.continue_action${symbol}(", "client_reply")
        with data.open("a") as out:
            print(f"def ContinueBytes.cil : List Nat := {list(cil)}", file=out)
            print(f"def ContinueBytes.grant : Nat := {grant}", file=out)
            print(f"def ContinueBytes.finalStatus : Nat := {final}", file=out)
        lean("ContinueBytes")
        lean("ContinueDecision", reject)

    check_gate(spec, gate, modules)
    clause = "    ensures { status ≡ 100 → 0 < remaining → result ≡ 1 }\n"
    check_gate(spec.replace(clause, ""), gate, modules, "rattleAgreement")
    check_gate(spec, gate[:37] + bytes([103]) + gate[38:], modules, "cilAgreement")
    changed = {p: text.replace("icmp uge i64 %r_16, 200", "icmp uge i64 %r_16, 201")
               for p, text in modules.items()}
    check_gate(spec, gate, changed, "bloodAgreement")


if __name__ == "__main__":
    assembly = ROOT / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
    code = csharp(assembly, "stop-upload")
    gate = csharp(assembly, "continue-action")
    print("OnContinueHead", gate.hex())
    print("Http11.dll", hashlib.sha256(assembly.read_bytes()).hexdigest(), "StopUpload", code.hex())
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        ir = work / "ir"
        subprocess.run(["blood", "build", "--emit", "ir", "-o", ir],
                       cwd=ROOT / "examples/client/blood", check=True)
        verify(work, code, gate, {p: p.read_text() for p in ir.glob("*.ll")})
