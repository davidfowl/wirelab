"""Check the Blood host's interim admission branch before optimization."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from verification.blood_grant import definitions
from verification.blood_handoff import compile_lean

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def refusal_pointer(body, block):
    # The compiler renumbers temporaries when Response changes. Bind both
    # stores to the same result and check where that pointer came from.
    stores = re.findall(rf"^bb_{block}:\n  store i8 0, ptr (%areg_\d+), align 1$", body, re.M)
    if len(stores) != 1:
        raise ValueError("Expected one Early Hints refusal")
    pointer = stores[0]
    address = f"  {pointer} = getelementptr inbounds i8, ptr %__sret, i64 0"
    if body.splitlines().count(address) != 1:
        raise ValueError("Unexpected Early Hints result pointer")
    return pointer


def hints_offset(modules):
    # The place of Response.hints moves when Response gains a field. Take it
    # from the only byte that Response.early_hints sets to true.
    _, copies = definitions(modules, "Response.early_hints")
    found = {tuple(re.findall(r"^  (%gep_f_\d+) = getelementptr inbounds i8, ptr %arg_0, i64 (\d+)\n"
                              r"(?:  %\S+ = zext i1 true to i8\n)?  store i8 (?:1|%\S+), ptr \1, align 1$", body, re.M))
             for body in (copy[0] for copy in copies)}
    if len(found) != 1 or len(places := found.pop()) != 1:
        raise ValueError("Expected one field set by Response.early_hints")
    return places[0][1]


def decode(body, encoder, hints):
    template = (HERE / "guard.template").read_text().rstrip().replace("$ENCODER", "$" + encoder)
    template = template.replace("$HINTS", hints)
    template = template.replace("$CAP", refusal_pointer(body, 6))
    template = template.replace("$FIELDS", refusal_pointer(body, 13))
    pattern = re.escape(template).replace("PRED", "(eq|ne)")
    pattern = pattern.replace("SKIP", "(true|false)").replace("INVERT", "(true|false)")
    # bb_15 sends an admitted HTTP/1.1 hint. The other admitted path
    # jumps via bb_11 and bb_9 straight to the increment in bb_20.
    pattern += r"\n  call fastcc void @blood\$wire_wire.transmit_[a-f0-9]+\$[a-f0-9]+\(.*?, ptr %arg_0, ptr %arg_4, i64 %r_18\)"
    increment = """bb_20:
  %r_26 = select i1 true, i8 0, i8 0
  %r_28 = load i64, ptr %slot_9, align 8
  %ovp_9 = call { i64, i1 } @llvm.uadd.with.overflow.i64(i64 %r_28, i64 1)"""
    match = re.search("^" + pattern + "$", body, re.M)
    if not match or increment not in body:
        raise ValueError("Unrecognized hint admission blocks")
    equal = "true" if match[1] == "eq" else "false"
    return f"⟨{equal}, {match[3]}⟩ {match[2]}"


def extract(modules):
    encoder, _ = definitions(modules, "encode_hints")
    hints = hints_offset(modules)
    names = {name for text in modules.values()
             for name in re.findall(r"^define .*?@blood\$wire_wire\.(send_hints_[a-f0-9]+)\$", text, re.M)}
    [name] = names
    _, copies = definitions(modules, name)
    [guard] = {decode(m[0], encoder, hints) for m in copies}
    # Change one operation at a time, retaining the branch targets.
    body = copies[0][0]
    location = refusal_pointer(body, 6) + " = getelementptr inbounds i8, ptr %__sret, i64 "
    try:
        decode(body.replace(location + "0", location + "8"), encoder, hints)
    except ValueError as error:
        if str(error) != "Unexpected Early Hints result pointer":
            raise
    else:
        raise AssertionError("Accepted an offset result pointer")
    try:
        decode(body, encoder, str(int(hints) + 1))
    except ValueError as error:
        if str(error) != "Unrecognized hint admission blocks":
            raise
    else:
        raise AssertionError("Accepted a loop over another Response field")
    wrong_cap = decode(body.replace("icmp eq i64 %r_2, %r_3", "icmp ne i64 %r_2, %r_3"), encoder, hints)
    wrong_fields = decode(body.replace("xor i1 %r_11, true", "xor i1 %r_11, false"), encoder, hints)
    wrong_version = decode(body.replace("xor i1 %r_8, true", "xor i1 %r_8, false"), encoder, hints)
    return f"""import BloodEarlyHints
open BloodEarlyHints
theorem linked : VersionExact {guard} := by rw [versionCharacterize]; decide
theorem swapped : ¬VersionExact {wrong_cap} := by rw [versionCharacterize]; decide
theorem invalid : ¬VersionExact {wrong_fields} := by rw [versionCharacterize]; decide
theorem reversed : ¬VersionExact {wrong_version} := by rw [versionCharacterize]; decide
theorem legacy (cap : Nat) (hints : List Bool) :
    counts {guard} true 0 cap hints = (min cap hints.length, 0) :=
  legacyCounts linked 0 cap hints (Nat.zero_le cap)
#print axioms legacy
#print axioms reversed
#print axioms linked
#print axioms swapped
#print axioms invalid
"""


def read_export(ir, entry="hints.main"):
    # The guard can be present even if the entry module was lost. Check
    # inventory independently of the proof. Trust the compiler's manifest.
    lines = (ir / "MANIFEST.txt").read_text().splitlines()
    if lines[:2] != ["schema: b2.seed.ir.v1", f"entry: {entry}"]:
        raise ValueError(f"Expected a Blood v1 {entry} export")
    expected = {}
    for row in lines[2:]:
        if row.startswith(("target: ", "cc: ", "cc-path: ", "cflags: ")):
            continue
        name, size, _ = row.split()
        if name in expected or not name.endswith(".ll"):
            raise ValueError(f"Unexpected manifest member {name}")
        expected[name] = int(size)
    modules = {path.name: path.read_bytes() for path in ir.glob("*.ll")}
    if {name: len(data) for name, data in modules.items()} != expected:
        raise ValueError("LLVM files or lengths differ from the Blood manifest")
    if sum(len(re.findall(rb"^define i32 @main\(", data, re.M)) for data in modules.values()) != 1:
        raise ValueError("Expected one native entry point")
    return {name: data.decode() for name, data in modules.items()}


def check(work, ir=None):
    if ir is None:
        ir = work / "ir"
        subprocess.run(["blood", "build", "--emit", "ir", "-o", ir], cwd=HERE / "blood",
                       timeout=300, check=True)
    (work / "Extracted.lean").write_text(extract(read_export(ir)))
    for module in ("EarlyHints", "BloodEarlyHints"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
        compile_lean(work, module)
    compile_lean(work, "Extracted", "linked", "swapped", "invalid", "reversed", "legacy")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modules", type=Path, help="check an existing IR export without rebuilding")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory), args.modules)
