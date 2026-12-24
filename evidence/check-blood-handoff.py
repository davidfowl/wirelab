"""Rebuild a one-status omission and show which obligations detect it."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance import handoff
from verification.blood_handoff import decision


def compile_lean(work, module, *claims):
    result = subprocess.run(["lean", "-o", module + ".olean", module + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), text=True, timeout=180,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout)
    for claim in claims:
        match = re.search(rf"'{re.escape(claim)}' depends on axioms: \[(.*?)\]", result.stdout, re.S)
        if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
            raise RuntimeError(result.stdout)
    print(result.stdout, end="")


def experiment(work, app, control):
    ir = work / ("changed-ir" if control else "ir")
    subprocess.run(["blood", "build", "--emit", "ir", "-o", ir], cwd=app, check=True, timeout=240)
    modules = {path: path.read_text() for path in ir.glob("*.ll")}
    (work / "HandoffNumbers.lean").write_text(decision(modules))
    compile_lean(work, "HandoffNumbers")
    compile_lean(work, "BloodHandoff")
    if not control:
        shutil.copy(ROOT / "lean/BloodHandoffAgreement.lean", work)
        compile_lean(work, "BloodHandoffAgreement", "refines", "ownerAgreement")
        # Preserve the helper, but drop the selection state at the call.
        changed = {p: text.replace("i64 %r_186, i1 %r_187)", "i64 1, i1 %r_187)")
                   for p, text in modules.items()}
        try:
            decision(changed)
        except ValueError as error:
            if str(error) != "Unexpected Blood handoff call":
                raise
            print("Rejected constant selection in the Blood caller.")
        else:
            raise AssertionError("missed caller mutation")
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
    for module in ("Handoff", "Relay", "Upgrade", "HandoffDecision", "BloodHandoff"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
        if module != "BloodHandoff":
            compile_lean(work, module)
    experiment(work, ROOT / "tests/library/blood", False)
    for directory in ("src/blood", "tests/library/blood"):
        (work / directory).mkdir(parents=True)
        for src in (ROOT / directory).glob("[!.]*.blood"):
            shutil.copy(src, work / directory)
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    source = work / "src/blood/handoff.blood"
    text = source.read_text()
    if text.count("status >= 200 && status < 300") != 1:
        raise ValueError("missing CONNECT gate")
    source.write_text(text.replace("status >= 200 && status < 300", "status >= 200 && status < 299"))
    app = work / "tests/library/blood"
    experiment(work, app, True)

    # Even querying the original HTTP handle after the consuming call
    # must fail at compile time. Require the specific linearity diagnostic.
    probe = app / "handoff.blood"
    lines = probe.read_text().splitlines()
    [call] = [i for i, line in enumerate(lines) if "open_channel(move client, fields[0]" in line]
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
