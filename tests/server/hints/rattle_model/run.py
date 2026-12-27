"""Check the Rattle hint loop and all subsets of six controlled source edits."""
from itertools import product
from pathlib import Path
import subprocess
import tempfile

from .projection import (
    GRANT, MUTATIONS, PREMISES, REPEAT, check_premises, first_visit_only, mutate_loop, project,
)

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
    if not first_visit_only(source):
        raise ValueError("100 Continue is no longer limited to the first visit")
    yield "open HintLoop"
    yield f"example : {record(actual)} = correct := by rfl"
    yield "#print axioms HintLoop.checked"
    yield "#print axioms HintLoop.callbackBound"
    yield "#print axioms HintLoop.finalAloneMissesFlush"
    yield "#print axioms HintLoop.validatedBudget"
    yield "#print axioms HintLoop.zeroLimitMissed"
    yield "#print axioms HintLoop.uploadBudget"
    # Vary the 100 sender and the 103 debit independently. Even if the
    # loop refuses the hint, a duplicate 100 must fail the witness.
    for repeat, forget in product((False, True), repeat=2):
        altered = source.replace(GRANT, REPEAT) if repeat else source
        if forget:
            altered = mutate_loop(altered, *MUTATIONS["chargeGrant"])
        sender = str(first_visit_only(altered)).lower()
        rules = record(project(altered))
        negation = "¬ " if repeat or forget else ""
        yield f"example : {negation}resumeWitness {sender} {rules} := by decide"

    for bits in product((True, False), repeat=len(FIELDS)):
        altered = source
        for key, keep in zip(FIELDS, bits, strict=True):
            if not keep:
                altered = mutate_loop(altered, *MUTATIONS[key])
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
                              ("constructor", "")):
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
    # Neither recognized sender accepts an Expect head without a body.
    try:
        unknown = GRANT.replace(GRANT.splitlines()[0], "            if h.expect {")
        first_visit_only(source.replace(GRANT, unknown))
    except ValueError as error:
        if str(error) != "missing or ambiguous Continue guard":
            raise
    else:
        raise AssertionError("unrecognized Continue edit accepted")
    # This edit is outside the projection vocabulary. Never silently map
    # a new control-flow decision to a previously checked model.
    altered = mutate_loop(source, "if tunnel || left == 0 {", "if left == 0 {")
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
          " and all 64 rule combinations. Upload budget proved for any number of resumes."
          " Checked four sender/debit combinations. Both unknown guard edits and three premise changes refused.")


if __name__ == "__main__":
    main()
