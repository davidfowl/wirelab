"""Check the public C# switch path, then let compatibility also release a closing 101."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.close_control import scope_control
from verification.blood_handoff import compile_lean
from verification.connect_close import extract
from verification.switch_path import library_inputs

PROJECT = Path("tests/library/csharp")
OUTPUT = PROJECT / "bin/Release/net11.0"


def prove(work, root, changed):
    assembly = root / OUTPUT / "Http11.dll"
    library_inputs(assembly, work)
    extract(assembly, work / "ConnectCloseBytes.lean")
    for module in ("Policy", "Selector", "Upgrade", "Handoff", "Relay", "HandoffDecision", "ConnectPolicy",
                   "LocalIL", "UpgradeBytes", "UpgradeIL", "SwitchBytes", "SwitchIL", "ConnectCloseBytes"):
        if not module.endswith("Bytes"):
            if changed and module not in ("UpgradeIL", "SwitchIL"):
                continue
            shutil.copy(ROOT / f"lean/{module}.lean", work)
        compile_lean(work, module)
    shutil.copy(ROOT / "lean/ConnectCloseIL.lean", work)
    if not changed:
        compile_lean(work, "ConnectCloseIL", "ConnectCloseIL.shape", "ConnectCloseIL.effective", "ConnectCloseIL.ownerAgreement")
        return
    # Require failure at byte recognition. A failed build or an unrelated
    # extraction failure must not count as a detected change.
    run = subprocess.run(["lean", "ConnectCloseIL.lean"], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                         capture_output=True, text=True, timeout=180)
    if run.returncode != 1 or "'ConnectCloseIL.shape' depends on axioms: [sorryAx]" not in run.stdout:
        raise RuntimeError(run.stdout + run.stderr)
    print("Lean rejected the altered close branch at ConnectCloseIL.shape. SwitchIL still passed.")


def check(work):
    prove(work, ROOT, False)
    for folder in (Path("src/csharp"), PROJECT):
        shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("bin", "obj"))
    source = work / "src/csharp/SwitchReader.cs"
    original = "!(tunnel && allowConnectClose)"
    if source.read_text().count(original) != 1:
        raise ValueError("missing switch close rule")
    source.write_text(source.read_text().replace(original, "!((tunnel || status == 101) && allowConnectClose)"))
    subprocess.run(["dotnet", "build", "-c", "Release"], cwd=work / PROJECT, check=True)
    prove(work, work, True)
    scope_control(["dotnet", str(work / OUTPUT / "Checks.dll")])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
