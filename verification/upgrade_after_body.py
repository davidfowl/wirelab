"""Replay the two .NET Release decisions that guard ownership after an upload."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.blood_handoff import compile_lean
from verification.outbound import csharp

LIB = Path("Http11/bin/Release/net11.0/Http11.dll")


def without_close(work):
    """Build a control with just the final close check removed."""
    src = work / "csharp"
    shutil.copytree(ROOT / "src/csharp", src, ignore=shutil.ignore_patterns("bin", "obj"))
    gate = src / "ServerHandoff.cs"
    source = gate.read_text()
    guard = "!close && !draining && (tunnel ?"
    if source.count(guard) != 1:
        raise ValueError("Expected one handoff close check")
    gate.write_text(source.replace(guard, "!draining && (tunnel ?"))
    subprocess.run(["dotnet", "build", "Http11", "-c", "Release", "--disable-build-servers"],
                   cwd=src, check=True, timeout=180)
    return src / LIB


def replay(work, tested, changed):
    """Keep the transport observer fixed and replace only the library it loads."""
    probe = work / "replay"
    probe.mkdir()
    for name in ("Upgrade.dll", "Upgrade.deps.json", "Upgrade.runtimeconfig.json"):
        shutil.copy(tested.parent / name, probe)
    shutil.copy(changed, probe / "Http11.dll")
    result = subprocess.run(["dotnet", "Upgrade.dll"], cwd=probe, capture_output=True,
                            text=True, timeout=120)
    # A timeout, loader error or unrelated assertion cannot satisfy this control.
    expected = ("Unexpected switch on incomplete input: HTTP/1.1 100 Continue\n\n"
                "HTTP/1.1 101 Switching Protocols\n")
    if not result.returncode or expected not in result.stderr:
        raise RuntimeError("Expected a premature 101 on unfinished input\n" +
                           result.stdout + result.stderr)
    print("Transport observer caught 100 followed by 101 on unfinished input")


def check(work):
    lib = ROOT / "src/csharp" / LIB
    tested = ROOT / "tests/server/upgrade/bin/Release/net11.0/Http11.dll"
    if tested.read_bytes() != lib.read_bytes():
        raise ValueError("Rebuild tests/server/upgrade to test the inspected library")
    changed = without_close(work)
    close = csharp(lib, "request-close")
    if close != csharp(changed, "request-close"):
        raise ValueError("The control changed CloseAfterRequest")
    (work / "RequestEndBytes.lean").write_text(f"def RequestEndBytes.cil : List Nat := {list(close)}\n")
    print("CloseAfterRequest", close.hex())
    with (work / "SwitchBytes.lean").open("w") as definitions:
        for key, assembly in (("ready", lib), ("changed", changed)):
            code = csharp(assembly, "handoff-ready")
            print(key, hashlib.sha256(assembly.read_bytes()).hexdigest(), "HandoffReady", code.hex())
            print(f"def SwitchBytes.{key} : List Nat := {list(code)}", file=definitions)
    for module in ("UpgradeRule", "RequestEnd", "RequestEndIL", "UpgradeAfterBody"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
    for module in ("UpgradeRule", "RequestEnd", "RequestEndBytes", "RequestEndIL", "SwitchBytes"):
        compile_lean(work, module)
    compile_lean(work, "UpgradeAfterBody", "UpgradeAfterBody.linked", "UpgradeAfterBody.suffix",
                 "UpgradeAfterBody.escapes", "UpgradeAfterBody.missingEnd")
    replay(work, tested, changed)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
