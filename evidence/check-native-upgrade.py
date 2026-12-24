"""Compare Rattle contracts and Blood Upgrade IR with the shared field reader."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.blood_handoff import compile_lean, copy_probe
from verification.native_upgrade import clauses, extract
from verification.upgrade_quota import check_reset


def emit(app, dest, namespace):
    subprocess.run(["blood", "build", "--emit", "ir", "-o", dest], cwd=app, check=True, timeout=240)
    modules = {p: p.read_text() for p in dest.glob("*.ll")}
    result = extract(modules, namespace)
    if namespace == "BloodReader":
        # A checked table alone would miss the caller overwriting its input.
        altered = {p: text.replace("i64 %r_101, i1 %r_102)", "i64 0, i1 %r_102)")
                   for p, text in modules.items()}
        try:
            extract(altered, namespace)
        except ValueError as error:
            if str(error) != "Unexpected Blood Upgrade transition":
                raise
            print("Rejected a constant summary supplied to the Blood lookup.")
        else:
            raise AssertionError("Missed changed summary at call")
    return result


def check(work):
    clauses(work)
    copy_probe(ROOT, work)
    app = work / "tests/library/blood"
    original = emit(app, work / "base-ir", "BloodReader")
    source = work / "src/blood/handoff.blood"
    entry = "priv fn upgrade_line(offer: str, d: [u8], mut msg: Incoming) -> bool {"
    text = source.read_text()
    if text.count(entry) != 1:
        raise ValueError("Missing Blood Upgrade accumulator")
    source.write_text(text.replace(entry, entry + "\n    msg.empty_protocols = 0"))
    changed = emit(app, work / "reset-ir", "BloodReset")
    (work / "BloodUpgrade.lean").write_text(original + changed)

    for name in ("Sections", "StrictLine", "SectionWire", "FieldWire", "Handoff", "Relay", "Upgrade",
                 "HandoffDecision", "ServerHandoff", "UpgradeFields", "UpgradeControl"):
        directory = "conformance" if name == "UpgradeControl" else "lean"
        shutil.copy(ROOT / directory / (name + ".lean"), work)
        compile_lean(work, name)
    compile_lean(work, "UpgradeClauses")
    compile_lean(work, "BloodUpgrade")
    shutil.copy(ROOT / "lean/NativeUpgrade.lean", work)
    claims = ("weakCharge", "items", "compose", "rattleExact", "rattleAgreement", "bounds",
              "bloodExact", "bloodAgreement", "resetControl")
    compile_lean(work, "NativeUpgrade", *("NativeUpgrade." + name for name in claims))
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=240)
    check_reset([str(ROOT / "tests/library/blood/checks")], [str(app / "checks")])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
