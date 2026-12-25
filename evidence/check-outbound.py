"""Compare the native contract, Release CIL and Blood IR with the buffered writer policy."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library.response_trailers import TCHAR
from verification import declaration
from verification.outbound import (
    blood, capacity, csharp, emit, field, trailers, translate, translate_capacity, translate_field,
    translate_trailers,
)

NATIVE = ROOT / "src/rattle/outbound/src/lib.rt"


def verify(work, code, budget_code, field_code, trailer_code, modules, assembly):
    env = dict(os.environ, LEAN_PATH=str(work))

    def lean(name, *theorems, reject=None, namespace="Outbound"):
        args = ["lean", "-o", name + ".olean", name + ".lean"]
        proc = subprocess.run(args, cwd=work, env=env, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=180)
        if reject:
            if proc.returncode != 1 or not any(f"'{namespace}.{reject}'" in line and "sorryAx" in line
                                               for line in proc.stdout.splitlines()):
                raise RuntimeError(proc.stdout[:1800])
            return
        if proc.returncode or "sorryAx" in proc.stdout or any(
                f"'{namespace}.{name}'" not in proc.stdout for name in theorems):
            raise RuntimeError(proc.stdout[:1800])
        print(proc.stdout, end="")

    for name in ("Policy", "Outbound", "BodyWrite", "OutboundIL", "DecimalBytes", "Decimal", "Positional",
                 "ResponseLength", "Sections", "ResponseBudget", "Trailers", "TrailerPairs",
                 "ResponseField", "FieldValue", "ResponseHead", "Chunks", "ChunkSafety", "Writes",
                 "TrailerBody", "InterruptedTrailers", "ResponseSections", "TrailerGate", "TrailerEnvelope",
                 "StrictLine", "SectionWire", "FieldWire", "TrailerNames", "DeclarationAppend"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)

    translate(NATIVE, work / "OutboundSpec.lean")
    lean("Policy")
    lean("OutboundSpec")
    lean("Outbound", "unique", "suffix")

    def check_write(values, reject=None):
        (work / "BodyWriteBytes.lean").write_text(f"def BodyWriteBytes.cil : List Nat := {list(values)}\n")
        lean("BodyWriteBytes")
        lean("BodyWrite", "exactFit", "selection", "boundary", namespace="BodyWrite", reject=reject)

    placement = csharp(assembly, "body-write")
    if placement[14] != 0x31:
        raise ValueError("Expected ble.s in response placement")
    check_write(placement[:14] + bytes([0x32]) + placement[15:], "exactFit")
    print("Lean rejected a separate write when a fixed body fits exactly.")
    check_write(placement)

    for dependency in ("DecimalBytes", "Decimal", "Positional"):
        lean(dependency)
    lean("ResponseLength", "recover", "boundary", "segmented", "shifted", namespace="ResponseLength")

    # Perturb only the writer. The decoder must still use the exact wire value.
    source = (work / "ResponseLength.lean").read_text()
    decimal_bytes = "(digits n).map UInt8.ofNat"
    if source.count(decimal_bytes) != 1:
        raise ValueError("Missing length formatter")
    (work / "LongField.lean").write_text(source.replace(decimal_bytes, "(digits (n + 1)).map UInt8.ofNat"))
    lean("LongField", reject="recover", namespace="ResponseLength")
    print("Lean rejected an extra byte in the declared length.")

    # Distinguish a missing requirement from a defect in a function body.
    clause = "    ensures { status ≡ 205 → size ≡ 0 → result ≡ 2 }\n"
    source = NATIVE.read_text()
    if source.count(clause) != 1:
        raise ValueError(clause)
    weak = work / "weak.rt"
    weak.write_text(source.replace(clause, ""))
    witness = work / "Witness.lean"
    translate(weak, witness)
    witness.write_text("import Outbound\n" + witness.read_text().replace("def outboundSpec", "def weakSpec") + """
namespace Outbound
theorem ambiguous :
    weakSpec 205 0 false 1 ∧ weakSpec 205 0 false 2 ∧
    ¬ outboundSpec 205 0 false 1 ∧ outboundSpec 205 0 false 2 ∧
    Wire.decide (Wire.responseRole false false 205) .absent .absent = .eof ∧
    Wire.decide (Wire.responseRole false false 205) .absent .valid = .fixed := by
  simp [weakSpec, outboundSpec, Wire.decide, Wire.responseRole]
#print axioms ambiguous
end Outbound
""")
    lean("Witness", "ambiguous")

    def check(binary, ir, reject=None):
        emit(work / "OutboundBytes.lean", binary, blood(ir))
        lean("OutboundBytes")
        lean("OutboundIL", "bloodAgreement", "csharpAgreement", "boundary", "wireBoundary", reject=reject)

    check(code, modules)

    translate_capacity(NATIVE, work / "CapacitySpec.lean")
    lean("CapacitySpec")
    lean("Sections")

    def check_slots(binary, ir, reject=None):
        emit(work / "CapacityBytes.lean", binary, capacity(ir), "CapacityBytes")
        lean("CapacityBytes")
        lean("ResponseBudget", "unique", "exact", "accepted", "cilAgreement", "bloodAgreement",
             reject=reject, namespace="ResponseBudget")

    check_slots(budget_code, modules)
    translate_field(NATIVE, work / "FieldSpec.lean")
    lean("FieldSpec")
    lean("Trailers")
    lean("TrailerPairs")

    def check_field(binary, ir, reject=None):
        emit(work / "FieldBytes.lean", binary, field(ir), "FieldBytes")
        lean("FieldBytes")
        lean("ResponseField", "unique", "line", "bloodAgreement", "cilAgreement",
             reject=reject, namespace="ResponseField")

    check_field(field_code, modules)
    lean("FieldValue", "padding", "interior", namespace="FieldValue")
    lean("ResponseHead", "normalized", "fitsHead", "boundary", "segmented", "ordered", "reversed",
         namespace="ResponseHead")

    # ResponseSections takes a validated, chunked response as its input.
    # Check the decision to enter that path before changing any other proofs.
    for name in ("Chunks", "ChunkSafety", "Writes", "TrailerBody", "InterruptedTrailers",
                 "ResponseSections"):
        lean(name)
    translate_trailers(NATIVE, work / "TrailerSpec.lean")
    lean("TrailerSpec")

    def check_trailers(binary, ir, reject=None):
        emit(work / "TrailerBytes.lean", binary, trailers(ir), "TrailerBytes")
        lean("TrailerBytes")
        lean("TrailerGate", "unique", "selected", "cilAgreement", "bloodAgreement",
             "agreement", "delivery", reject=reject, namespace="TrailerGate")

    check_trailers(trailer_code, modules)
    lean("TrailerEnvelope", "membership", "once", "declarationFits", "budget", "trailerBudget",
         "roundTrip", namespace="TrailerEnvelope")
    envelope = (work / "TrailerEnvelope.lean").read_text()
    for dependency in ("StrictLine", "SectionWire", "FieldWire"):
        lean(dependency)
    lean("TrailerNames", "ambiguous", "recover", "earliest", "order", "bytes", "coverage",
         "splitLines", namespace="TrailerNames")

    separators = [declaration.native(), declaration.cil(assembly), declaration.blood(modules)]

    def check_append(values, reject=None):
        declaration.emit(work / "DeclarationBytes.lean", *values)
        lean("DeclarationBytes")
        lean("DeclarationAppend", "unique", "cilAgreement", "cilAtOffset", "bloodAgreement", "fold", "readback",
             reject=reject, namespace="DeclarationAppend")

    check_append(separators)
    for index, theorem in enumerate(("unique", "cilAgreement", "bloodAgreement")):
        mutated = separators.copy()
        mutated[index] = [59, 32]
        check_append(mutated, theorem)
        print("Lean rejected a semicolon in", ("Rattle", "CIL", "Blood IR")[index])
    check_append(separators)

    # Check the exact alphabet used by the socket tests, independently of
    # the three implementations' language-specific predicates.
    (work / "Alphabet.lean").write_text(f"""import FieldWire
namespace TrailerNames
set_option maxRecDepth 8192 in
set_option maxHeartbeats 2000000 in
theorem alphabet : ∀ b : Fin 256, FieldWire.tchar b ↔ b.val ∈ {list(TCHAR)} := by decide
#print axioms alphabet
end TrailerNames
""")
    lean("Alphabet", "alphabet", namespace="TrailerNames")

    # The same width and the same selected names still pass all previous
    # envelope checks. Only the independent comma reader sees the difference.
    separator = "[44,32]"
    if envelope.count(separator) != 1:
        raise ValueError("Missing declaration separator")
    (work / "BadSeparator.lean").write_text(envelope.replace(separator, "[59,32]"))
    lean("BadSeparator", "membership", "once", "declarationFits", "budget", "trailerBudget",
         "roundTrip", namespace="TrailerEnvelope")
    reader = (work / "TrailerNames.lean").read_text()
    (work / "ReadBadSeparator.lean").write_text(reader.replace("import TrailerEnvelope", "import BadSeparator"))
    lean("ReadBadSeparator", reject="recover", namespace="TrailerNames")
    print("Lean rejected a semicolon between declared names after the envelope proofs passed.")

    charge = "app.length + 1 ≤ cap"
    if envelope.count(charge) != 1:
        raise ValueError("Missing trailer declaration charge")
    (work / "NoTrailerSlot.lean").write_text(envelope.replace(charge, "app.length ≤ cap"))
    lean("NoTrailerSlot", reject="budget", namespace="TrailerEnvelope")
    print("Lean rejected forgetting the Trailer header slot.")

    if trailer_code[:2] != bytes([2, 25]):
        raise ValueError("Unexpected trailer gate plan test")
    check_trailers(bytes([2, 24]) + trailer_code[2:], modules, "cilAgreement")
    print("Lean rejected CIL selecting trailers on the length-only plan.")
    old_gate = "%r_2 = icmp eq i8 %r_1, 3\n  br i1 %r_2, label %bb_2, label %bb_3"
    changed = {p: text.replace(old_gate, old_gate.replace(", 3\n", ", 1\n")) for p, text in modules.items()}
    if changed == modules:
        raise ValueError("Missing content plan comparison in Blood IR")
    check_trailers(trailer_code, changed, "bloodAgreement")
    print("Lean rejected Blood selecting trailers on the no-length plan.")

    writer = (work / "ResponseHead.lean").read_text()
    ordered = "TrailerPairs.write (fs.map spaced)"
    if writer.count(ordered) != 1:
        raise ValueError("Missing ordered field encoder")
    (work / "Reversed.lean").write_text(writer.replace(ordered, "TrailerPairs.write (fs.reverse.map spaced)"))
    lean("Reversed", reject="ordered", namespace="ResponseHead")
    print("Lean rejected reversing the response field list.")

    capture = "fs.map FieldValue.normalize, rest"
    if writer.count(capture) != 1:
        raise ValueError("Missing normalized reader")
    (work / "RawValue.lean").write_text(writer.replace(capture, "fs, rest"))
    lean("RawValue", reject="normalized", namespace="ResponseHead")
    print("Lean rejected publishing raw field bytes as normalized values.")

    if field_code[14] != 254:
        raise ValueError("Unexpected low byte of the CIL field budget")
    check_field(field_code[:14] + bytes([255]) + field_code[15:], modules, "cilAgreement")
    print("Lean rejected CIL granting one extra byte to the value.")
    old_width = "%r_2 = sub nuw i64 8192, 2"
    changed = {p: text.replace(old_width, "%r_2 = sub nuw i64 8192, 1") for p, text in modules.items()}
    if changed == modules:
        raise ValueError("Missing separator width in Blood IR")
    check_field(field_code, changed, "bloodAgreement")
    print("Lean rejected Blood charging only the colon.")

    if budget_code[:2] != bytes([31, 99]):
        raise ValueError("Unexpected initial field capacity")
    check_slots(bytes([31, 100]) + budget_code[2:], modules, "cilAgreement")
    print("Lean rejected a CIL response capacity that forgot Date.")
    old_slot = "bb_6:\n  store i64 1, ptr %slot_5, align 8"
    changed = {p: text.replace(old_slot, old_slot.replace("i64 1", "i64 0")) for p, text in modules.items()}
    if changed == modules:
        raise ValueError("Missing length reservation in Blood IR")
    check_slots(budget_code, changed, "bloodAgreement")
    print("Lean rejected a Blood response capacity that forgot Content-Length.")

    if code[61] != 0x18:
        raise ValueError("Unexpected HEAD opcode")
    check(code[:61] + bytes([0x19]) + code[62:], modules, "csharpAgreement")
    print("Lean rejected CIL selecting content on HEAD.")
    old = "store i8 2, ptr %slot_8, align 1\n  br label %bb_31\nbb_30:"
    changed = {p: text.replace(old, old.replace("i8 2", "i8 1")) for p, text in modules.items()}
    if changed == modules:
        raise ValueError("Missing 205 result in IR")
    check(code, changed, "bloodAgreement")
    print("Lean rejected Blood IR omitting the length on 205.")


def main():
    for project in ("verification/inspect", "tests/library/csharp"):
        subprocess.run(["dotnet", "build", project, "-c", "Release"], cwd=ROOT, check=True)
    assembly = ROOT / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
    print("Http11.dll", hashlib.sha256(assembly.read_bytes()).hexdigest())
    code = csharp(assembly)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        ir = work / "ir"
        subprocess.run(["blood", "build", "--emit", "ir", "-o", ir],
                       cwd=ROOT / "tests/library/blood", check=True)
        verify(work, code, csharp(assembly, "capacity"), csharp(assembly, "field"),
               csharp(assembly, "trailers"), {p: p.read_text() for p in ir.glob("*.ll")}, assembly)


if __name__ == "__main__":
    main()
