"""Check the Rattle upload and handoff contracts against the common Lean rule."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from verification.blood_handoff import compile_lean
from verification.outbound import translate_clauses

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "src/rattle/outbound/src/lib.rt"


def check(work):
    translate_clauses(SOURCE, work / "RetireClauses.lean",
                      "pub fn request_close(closing: bool, complete: bool) -> u8",
                      r"(?:closing|complete) ≡ (?:true|false)|result ≡ [01]",
                      "def retireSpec (closing complete : Bool) (result : Nat) : Prop :=")

    signature = "pub fn server_ready(closing: bool, tunnel: bool, connect: bool, selected: bool) -> u8"
    # Scope the deletion to this function. Other gates also reject closure.
    header, sep, tail = SOURCE.read_text().partition(signature + "\n")
    clauses, brace, body = tail.partition("\n{")
    guard = "    ensures { closing ≡ true → result ≡ 0 }"
    if not sep or not brace or clauses.splitlines().count(guard) != 1:
        raise ValueError("Expected one closure obligation in server_ready")
    weak = work / "weak.rt"
    weak.write_text(header + sep + "\n".join(line for line in clauses.splitlines() if line != guard)
                    + brace + body)
    for name, path in (("Ready", SOURCE), ("Weak", weak)):
        translate_clauses(path, work / (name + "Clauses.lean"), signature,
                          r"(?:closing|tunnel|connect|selected) ≡ (?:true|false)|result ≡ [01]",
                          f"def {name.lower()}Spec (closing tunnel connect selected : Bool) "
                          "(result : Nat) : Prop :=")

    for module in ("RequestEnd", "UpgradeRule", "RattleUpgradeAfterBody"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
    for module in ("RequestEnd", "UpgradeRule", "RetireClauses", "ReadyClauses", "WeakClauses"):
        compile_lean(work, module)
    claims = ("retirement", "linked", "suffix", "ignoringClose", "missingEnd")
    compile_lean(work, "RattleUpgradeAfterBody", *("RattleUpgradeAfterBody." + n for n in claims))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check(Path(directory))
