"""Compare Blood's server gate to Lean and replay an omitted offer check."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance import server_handoff
from verification.blood_handoff import compile_lean, copy_probe
from verification.blood_server import extract


def emit(app, output):
    subprocess.run(["blood", "build", "--emit", "ir", "-o", output], cwd=app, check=True, timeout=240)
    return {path: path.read_text() for path in output.glob("*.ll")}


def replace(source, old, new):
    text = source.read_text()
    if text.count(old) != 1:
        raise ValueError(f"Expected exactly one {old!r} in {source}")
    source.write_text(text.replace(old, new))


def check_lifetime(app, old, new, diagnostic, location):
    probe = app / "server_handoff.blood"
    original = probe.read_text()
    replace(probe, old, new)
    result = subprocess.run(["blood", "check"], cwd=app, text=True, timeout=180,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    probe.write_text(original)
    if (not result.returncode or diagnostic not in result.stdout or location not in result.stdout
            or "error: 1 definition(s) refused" not in result.stdout):
        raise RuntimeError(result.stdout)
    print("Blood", diagnostic, "in", location)


def check(work):
    copy_probe(ROOT, work)
    app = work / "tests/library/blood"
    for module in ("Handoff", "Upgrade", "Relay", "ServerHandoff", "BloodServerIR"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
        compile_lean(work, module)

    modules = emit(app, work / "ir")
    (work / "BloodServerGraph.lean").write_text(extract(modules, "serverCode"))
    compile_lean(work, "BloodServerGraph")
    shutil.copy(ROOT / "lean/BloodServerAgreement.lean", work)
    compile_lean(work, "BloodServerAgreement", "BloodServerAgreement.complete",
                 "BloodServerAgreement.agreement", "BloodServerAgreement.owner")
    changed = {p: text.replace("i1 %r_72, i1 %r_73)", "i1 %r_72, i1 true)")
               for p, text in modules.items()}
    try:
        extract(changed, "changedCode")
    except ValueError as error:
        if str(error) != "Unexpected Blood server handoff call":
            raise
        print("Rejected constant offer at the call site.")
    else:
        raise AssertionError("missed caller mutation")
    del modules, changed

    [case] = [c for c in server_handoff.schedules() if c.name == "unselected width=1"]
    command = [str(app / "checks"), "--server-handoff"]
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=240)
    server_handoff.check(command, [case])

    check_lifetime(app, "if !write(data.view_of())", "let retained = write\n            if !retained(data.view_of())",
                   "rejected second_class_closure", "checks.wire_Handler_for_SwitchEcho")
    check_lifetime(app, "let expected_failure =", "let _ = std.sys.Net.native_fd(peer)\n        let expected_failure =",
                   "rejected use_after_move: use of moved value `peer`", "checks.switch_row")

    # Keep the same expression shape, reading nomination twice instead of membership.
    replace(work / "src/blood/server_handoff.blood", "method_ok && nominated && offered", "method_ok && nominated && nominated")
    graph = extract(emit(app, work / "changed-ir"), "changedCode")
    (work / "Counterexample.lean").write_text("import BloodServerGraph\n" + graph + """
theorem noOffer :
    execute serverCode false true false false false false true false = some false ∧
    execute changedCode false true false false false false true false = some true := by decide
#print axioms noOffer
""")
    compile_lean(work, "Counterexample", "noOffer")
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=240)
    try:
        server_handoff.check(command, [case])
    except ValueError as error:
        if str(error) != "unselected width=1: wrong protocol owner count":
            raise
        print("Observer rejected the omitted offer check at", error)
    else:
        raise AssertionError("missed unoffered switch")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
