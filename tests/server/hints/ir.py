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


def decode(body, encoder):
    template = (HERE / "guard.template").read_text().rstrip().replace("$ENCODER", "$" + encoder)
    pattern = re.escape(template).replace("PRED", "(eq|ne)").replace("INVERT", "(true|false)")
    # Require both exits, including the path that skips the encoder at
    # exhaustion. Unknown control flow requires a new interpretation.
    pattern += r"\n  %r_13 = select i1 true, i8 0, i8 0\n  %r_16 = load i64, ptr %slot_6, align 8\n"
    pattern += r"  call fastcc void @blood\$wire_wire\.transmit_[a-f0-9]+\$[a-f0-9]+\(.*?, ptr %arg_0, ptr %arg_4, i64 %r_16\)"
    match = re.search("^" + pattern + "$", body, re.M)
    if not match or "  store i64 %arg_5, ptr %slot_5, align 8" not in body:
        raise ValueError("Unrecognized hint admission blocks")
    equal = "true" if match[1] == "eq" else "false"
    return f"⟨{equal}, {match[2]}⟩"


def extract(modules):
    encoder, _ = definitions(modules, "encode_hints")
    names = {name for text in modules.values()
             for name in re.findall(r"^define .*?@blood\$wire_wire\.(send_hints_[a-f0-9]+)\$", text, re.M)}
    [name] = names
    _, copies = definitions(modules, name)
    [guard] = {decode(m[0], encoder) for m in copies}
    # Change one operation at a time, retaining the branch targets.
    body = copies[0][0]
    wrong_cap = decode(body.replace("icmp eq i64 %r_2, %r_3", "icmp ne i64 %r_2, %r_3"), encoder)
    wrong_fields = decode(body.replace("xor i1 %r_6, true", "xor i1 %r_6, false"), encoder)
    return f"""import BloodEarlyHints
open BloodEarlyHints
theorem linked : Exact {guard} := by rw [characterize]; decide
theorem swapped : ¬Exact {wrong_cap} := by rw [characterize]; decide
theorem invalid : ¬Exact {wrong_fields} := by rw [characterize]; decide
#print axioms linked
#print axioms swapped
#print axioms invalid
"""


def check(work, ir=None):
    if ir is None:
        ir = work / "ir"
        subprocess.run(["blood", "build", "--emit", "ir", "-o", ir], cwd=HERE / "blood",
                       timeout=300, check=True)
    (work / "Extracted.lean").write_text(extract({p: p.read_text() for p in ir.glob("*.ll")}))
    for module in ("EarlyHints", "BloodEarlyHints"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
        compile_lean(work, module)
    compile_lean(work, "Extracted", "linked", "swapped", "invalid")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modules", type=Path, help="check an existing IR export without rebuilding")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory), args.modules)
