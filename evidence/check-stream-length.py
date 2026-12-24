"""Check .NET 11 CIL, native Rattle clauses and Blood IR against the portable stream contract."""
from pathlib import Path
import hashlib
import os
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from verification.blood_grant import compare, definitions
from verification.outbound import csharp, translate_clauses

assembly = root / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
code = csharp(assembly, "stream-length")
print("HTTP library", hashlib.sha256(assembly.read_bytes()).hexdigest(), "Debit", code.hex())
if code[2] != 0x30:
    raise ValueError("expected bgt.s")


def lean(work, name, reject=False):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), capture_output=True, text=True, timeout=60)
    if reject:
        failures = re.findall(r"'(\w+\.\w+)' depends on axioms: \[.*?sorryAx", result.stdout)
        expected = [reject]
        if reject == "StreamLengthIL.refines":
            expected.append("StreamLengthIL.complete")
            if "decode StreamDebitBytes.cil = some true" not in result.stdout:
                raise RuntimeError(result.stdout)
        if result.returncode != 1 or failures != expected:
            raise RuntimeError(result.stdout + result.stderr)
        print("Lean rejected the change at", reject)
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
        lean(work, "StreamLengthIL", reject="StreamLengthIL.refines" if data != code else None)

    # Verify the fit test independently of the modeled caller's subtraction.
    for name in ("StreamCommit", "StreamDecision"):
        shutil.copy(root / "lean" / (name + ".lean"), work)
    lean(work, "StreamCommit")
    ir = work / "ir"
    subprocess.run(["blood", "build", "--emit", "ir", "-o", ir],
                   cwd=root / "tests/library/blood", check=True)
    modules = {p: p.read_text() for p in ir.glob("*.ll")}
    contract = (root / "src/rattle/outbound/src/lib.rt").read_text()

    def check(source, modules, reject=None):
        spec = work / "contract.rt"
        spec.write_text(source)
        data = work / "StreamFitsBytes.lean"
        translate_clauses(spec, data, "pub fn stream_fits(left: usize, count: usize) -> u8",
                          r"(?:left|count|result) (?:≡|≤|<) (?:left|count|[01])",
                          "def streamFitsSpec (left count result : Nat) : Prop :=")
        symbol, copies = definitions(modules, "stream_fits")
        op, = re.findall(r"icmp (ule|ult) i64 %r_0, %r_1", copies[0][0])
        for body in copies:
            text = body[0]
            # A shard's inline copy can omit the primary's progress attributes.
            # Restore only those, then compare the whole body as usual.
            if body[1] == "available_externally" and " willreturn mustprogress #0 {" not in text:
                text = text.replace(" #0 {", " willreturn mustprogress #0 {", 1)
            compare("stream_fits", (text, body[1], body[2]), {"OP": op})
        callers = {name for text in modules.values() for name in re.findall(
            r"^define [^\n]*@blood\$wire_wire\.(write_segment_[a-f0-9]+)\$", text, re.M)}
        # Uploads and each handler type compile their own copy of the caller.
        if not callers:
            raise ValueError("missing write_segment")
        call = f"call fastcc i1 @blood$wire_wire.stream_fits${symbol}("
        for caller in callers:
            _, bodies = definitions(modules, caller)
            if any(body[0].count(call) != 1 for body in bodies):
                raise ValueError("missing or ambiguous stream_fits call in " + caller)
        with data.open("a") as out:
            print("def StreamFitsBytes.inclusive : Bool :=", "true" if op == "ule" else "false", file=out)
        lean(work, "StreamFitsBytes")
        lean(work, "StreamDecision", reject)

    check(contract, modules)
    clause = "    ensures { count ≤ left → result ≡ 1 }\n"
    check(contract.replace(clause, ""), modules, "StreamDecision.rattleAgreement")
    changed = {p: text.replace("icmp ule i64 %r_0, %r_1", "icmp ult i64 %r_0, %r_1")
               for p, text in modules.items()}
    check(contract, changed, "StreamDecision.bloodAgreement")
