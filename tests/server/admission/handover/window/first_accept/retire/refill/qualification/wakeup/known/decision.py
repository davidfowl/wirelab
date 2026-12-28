"""Compare the exact compiled helper against all six Lean decisions."""
from itertools import product
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from .build import checked, trial
from ...production import function

HERE = Path(__file__).parent


def check():
    original = preimage.source(preimage.ROOM)
    candidate = checked(trial.wakeup(trial.watcher(original)))
    rule = function(candidate, "pressure_hint")
    wrong = trial.probe.change(rule, "pressure_hint", "conflate")
    wrong = trial.probe.change(wrong, ".None => (false, false)", ".None => (false, !noticed)")
    outputs = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Hint.lean"],
                                      text=True, timeout=90).splitlines()
    tests = ["namespace wire", rule, wrong, 'test "only a known empty queue permits a hint" {']
    inputs = product((".None", ".Some(false)", ".Some(true)"), ("false", "true"))
    for i, ((state, noticed), result) in enumerate(zip(inputs, outputs, strict=True)):
        ready, arm = result.split()
        for name in ("pressure_hint", "conflate"):
            label = f"{name}_{i}"
            expected = "true" if i == 0 and name == "conflate" else arm
            tests.append(f"    let (r_{label}, a_{label}) = {name}({state}, {noticed})")
            tests.append(f"    assert r_{label} == {ready} && a_{label} == {expected}")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/"package.blood").write_bytes((trial.ROOT/"src/blood/package.blood").read_bytes())
        (root/"hint.blood").write_text("\n".join([*tests, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=root, check=True)
    print("6 native and Lean pairs, unknown before confirmation distinguishes the old rule")


if __name__ == "__main__":
    check()
