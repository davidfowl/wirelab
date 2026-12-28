"""Rebuild a one-status omission and show which obligations detect it."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance import handoff
from verification.close_control import scope_control
from verification.blood_handoff import compile_lean, copy_probe, decision


def experiment(work, app, control):
    ir = work / ("changed-ir" if control else "ir")
    subprocess.run(["blood", "build", "--emit", "ir", "-o", ir], cwd=app, check=True, timeout=240)
    modules = {path: path.read_text() for path in ir.glob("*.ll")}
    (work / "HandoffNumbers.lean").write_text(decision(modules))
    compile_lean(work, "HandoffNumbers")
    compile_lean(work, "BloodHandoff")
    if not control:
        shutil.copy(ROOT / "lean/BloodHandoffAgreement.lean", work)
        compile_lean(work, "BloodHandoffAgreement", "refines", "ownerAgreement",
                     "closeAgreement", "effective", "effectiveOwner")
        # Preserve the helper, but drop the selection state at the call.
        changed = {p: text.replace("i64 %r_200, i1 %r_201)", "i64 1, i1 %r_201)")
                   for p, text in modules.items()}
        assert changed != modules, "the original call moved"
        try:
            decision(changed)
        except ValueError as error:
            if str(error) != "Unexpected Blood handoff call":
                raise
            print("Rejected constant selection in the Blood caller.")
        else:
            raise AssertionError("missed caller mutation")
        # Model a missed option at one of the exchange call sites.
        altered = {p: text.replace("ptr %arg_3, i64 %r_14, ptr %arg_4",
                                  "ptr %arg_3, i64 %r_14, ptr null")
                   for p, text in modules.items()}
        assert altered != modules, "the original call moved"
        try:
            decision(altered)
        except ValueError as error:
            if str(error) != "Unexpected Blood options input":
                raise
            print("Rejected loss of ClientOptions in switch_exchange.")
        else:
            raise AssertionError("missed options mutation")

        # All three pre-optimization callers now stop the exception at 298.
        # The compiled handoff_gate body and its existing proof stay intact.
        altered = {p: text.replace("%r_188 = icmp ult i64 %r_187, 300",
                                   "%r_188 = icmp ult i64 %r_187, 299")
                   for p, text in modules.items()}
        assert altered != modules, "the original bound moved"
        (work / "HandoffNumbers.lean").write_text(decision(altered))
        compile_lean(work, "HandoffNumbers")
        compile_lean(work, "BloodHandoff")
        (work / "CallerOmission.lean").write_text("""import BloodHandoff
open BloodHandoff HandoffDecision HandoffNumbers
theorem helperStillCorrect : Refines gate := by
  intro t s c n k f
  cases t <;> cases c <;> simp [gate, first, limit, switch, single, and_assoc]
theorem wrongCaller : ¬ ConnectPolicy.Matches accepts := by
  intro h
  have bad := h true 299 true true false 0 false
  simp [accepts, gate, veto, close_first, close_limit] at bad
#print axioms helperStillCorrect
#print axioms wrongCaller
""")
        compile_lean(work, "CallerOmission", "helperStillCorrect", "wrongCaller")
        return

    (work / "Omission.lean").write_text("""import BloodHandoff
open BloodHandoff HandoffDecision HandoffNumbers
theorem omitted299 : ¬ Refines gate := by
  intro accepted
  have h := accepted true 299 false false 0 false
  simp [gate, first, limit] at h
#print axioms omitted299
""")
    compile_lean(work, "Omission", "omitted299")
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=240)
    command = [str(app / "checks"), "--handoff"]
    print("Omission passed", handoff.check(command, handoff.boundary_cases()), "boundary cases.")
    try:
        handoff.check(command, handoff.status_cases())
    except ValueError as error:
        if str(error) != "status.connect.299: expected 299, got failed":
            raise
        print("Expanded observer rejected the omission at", error)
    else:
        raise AssertionError("missed 299 omission")


def check(work):
    for module in ("Handoff", "Relay", "Upgrade", "HandoffDecision", "ConnectPolicy", "BloodHandoff"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
        if module != "BloodHandoff":
            compile_lean(work, module)
    experiment(work, ROOT / "tests/library/blood", False)
    copy_probe(ROOT, work)
    source = work / "src/blood/handoff.blood"
    text = source.read_text()
    original = "options.allow_connect_close && tunnel && status >= 200 && status < 300"
    if text.count(original) != 1:
        raise ValueError("missing CONNECT exception")
    source.write_text(text.replace(original,
        "options.allow_connect_close && (status == 101 || (tunnel && status >= 200 && status < 300))"))
    app = work / "tests/library/blood"
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=240)
    scope_control([str(app / "checks")])

    if text.count("if tunnel { return status >= 200 && status < 300") != 1:
        raise ValueError("missing CONNECT gate")
    source.write_text(text.replace("if tunnel { return status >= 200 && status < 300", "if tunnel { return status >= 200 && status < 299"))
    experiment(work, app, True)

    # Even querying the original HTTP handle after the consuming call
    # must fail at compile time. Require the specific linearity diagnostic.
    probe = app / "handoff.blood"
    lines = probe.read_text().splitlines()
    [call] = [i for i, line in enumerate(lines) if "let attempt = open_channel(move client, fields[0]" in line]
    lines.insert(call+1, "        let _ = wire.ClientConnection.can_send(client)")
    probe.write_text("\n".join(lines) + "\n")
    result = subprocess.run(["blood", "check"], cwd=app, text=True, timeout=180,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if (not result.returncode or "rejected use_after_move: use of moved value `client`" not in result.stdout
            or "checks.handoff_row" not in result.stdout or "error: 1 definition(s) refused" not in result.stdout):
        raise RuntimeError(result.stdout)
    print("Blood rejected use of the consumed HTTP client after handoff.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
