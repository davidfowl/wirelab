"""Check the Rattle hint loop and all subsets of six controlled source edits."""
from itertools import product
from pathlib import Path
import subprocess
import tempfile

from .projection import MUTATIONS, PREMISES, check_premises, project

HERE = Path(__file__).resolve().parent
LIB = HERE.parents[3] / "src/rattle/src/lib.rs"
FIELDS = ("chargeGrant", "spend", "suppress", "flush", "cancel", "expiry")


def record(flags):
    fields = [f"{key} := {str(flags[key]).lower()}" for key in FIELDS]
    return "({ " + ", ".join(fields) + " } : Rules)"


def checks(source):
    check_premises(source)
    actual = project(source)
    if set(actual) != set(FIELDS) or not all(actual.values()):
        raise ValueError(f"unexpected server rules: {actual}")
    yield "open HintLoop"
    yield f"example : {record(actual)} = correct := by rfl"
    yield "#print axioms HintLoop.checked"
    yield "#print axioms HintLoop.callbackBound"
    yield "#print axioms HintLoop.finalAloneMissesFlush"
    yield "#print axioms HintLoop.validatedBudget"
    yield "#print axioms HintLoop.zeroLimitMissed"
    for bits in product((True, False), repeat=len(FIELDS)):
        altered = source
        for key, keep in zip(FIELDS, bits, strict=True):
            if not keep:
                old, new = MUTATIONS[key]
                altered = altered.replace(old, new)
        flags = project(altered)
        if flags != dict(zip(FIELDS, bits, strict=True)):
            raise ValueError(f"wrong projection for {bits}: {flags}")
        rules = record(flags)
        negation = "" if all(bits) else "¬ "
        yield f"example : {negation}conforms {rules} := by decide"
        if bits.count(False) == 1:
            yield f"example : ¬ witness {rules} {bits.index(False)} := by decide"


def main():
    source = LIB.read_bytes().decode("utf-8")
    for name, replacement in (("maximum", "const MAX_INTERIM: usize = 17;"),
                              ("positive", "|| !(0..=MAX_INTERIM).contains(&self.max_interim)"),
                              ("constructor", ""), ("grant", "if h.expect {")):
        changed = source.replace(PREMISES[name], replacement)
        if project(changed) != project(source):
            raise AssertionError(f"premise edit changed loop: {name}")
        try:
            check_premises(changed)
        except ValueError as error:
            if str(error) != f"review hint premise: {name}":
                raise
        else:
            raise AssertionError(f"missed premise edit: {name}")
    # This edit is outside the projection vocabulary. Never silently map
    # a new control-flow decision to a previously checked model.
    altered = source.replace("if tunnel || left == 0 {", "if left == 0 {")
    try:
        project(altered)
    except ValueError as error:
        if str(error) != "unrecognized change to hint loop":
            raise
    else:
        raise AssertionError("unrecognized guard edit accepted")
    with tempfile.TemporaryDirectory() as folder:
        proof = Path(folder) / "Checked.lean"
        proof.write_text((HERE / "Loop.lean").read_text() + "\n" + "\n".join(checks(source)) + "\n")
        subprocess.run(["lean", "-DwarningAsError=true", proof], check=True, timeout=120)
    print("Rattle source matched. Lean checked the loop theorem, six individual witnesses"
          " and all 64 rule combinations. Unknown guard edit and four premise changes refused.")


if __name__ == "__main__":
    main()
