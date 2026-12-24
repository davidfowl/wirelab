"""Check the assembled .NET server decision and isolate handoff and field parsing mistakes."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance import handoff, server_handoff
from verification import upgrade_quota

INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"
CHECKS = Path("tests/library/csharp")
OUT = CHECKS / "bin/Release/net11.0"


def gate(dll):
    data = subprocess.check_output(["dotnet", INSPECT, "server-handoff", dll], text=True)
    return bytes.fromhex(data)


def compile_lean(work, name, *claims):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), timeout=180, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout[:2500])
    for claim in claims:
        if f"'{claim}' does not depend on any axioms" in result.stdout:
            continue
        match = re.search(rf"'{re.escape(claim)}' depends on axioms: \[(.*?)\]", result.stdout, re.S)
        if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
            raise RuntimeError(result.stdout)
    print(result.stdout, end="")


def check(work):
    for module in ("Handoff", "Upgrade", "Relay", "ServerHandoff"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
        compile_lean(work, module)
    baseline = gate(ROOT / OUT / "Http11.dll")
    if gate(ROOT / "src/csharp/bin/Release/net11.0/Direct.dll") != baseline:
        raise ValueError("Direct and library gates differ")
    print("Direct and public gates", baseline.hex())
    (work / "ServerHandoffBytes.lean").write_text(
        f"def ServerHandoffBytes.code : List Nat := {list(baseline)}\n")
    compile_lean(work, "ServerHandoffBytes")
    shutil.copy(ROOT / "lean/ServerHandoffIL.lean", work)
    compile_lean(work, "ServerHandoffIL", "ServerHandoffIL.complete", "ServerHandoffIL.agreement",
                 "ServerHandoffIL.owner")
    cases = {case.name: case for case in server_handoff.schedules()}

    def probe(project, name):
        server_handoff.check(["dotnet", str(project / OUT / "Checks.dll"), "--server-handoff"], [cases[name]])

    shutil.copy(ROOT / "global.json", work)
    for directory in (Path("src/csharp"), Path("src/csharp/Http11"), CHECKS):
        (work / directory).mkdir(parents=True)
        for src in (ROOT / directory).iterdir():
            if src.is_file() and src.suffix in (".cs", ".csproj"):
                shutil.copy(src, work / directory)
    source = work / "src/csharp/ServerHandoff.cs"
    original = source.read_text()
    for before, after, name, message in (
        ("get && nominated && offered", "get && offered", "advertisement width=1", "wrong protocol owner count"),
        ("await transport.FlushAsync(token);", "", "connect width=1", "owner started before the exact head was flushed"),
    ):
        probe(ROOT, name)
        if original.count(before) != 1:
            raise ValueError("Missing control site")
        source.write_text(original.replace(before, after))
        subprocess.run(["dotnet", "build", "-c", "Release"], cwd=work / CHECKS, check=True, timeout=180)
        altered = gate(work / OUT / "Http11.dll")
        if after:
            if altered == baseline:
                raise ValueError("Expected a changed gate")
            # Evaluate the changed code with the same interpreter. Supply a
            # genuine offer without a Connection option naming Upgrade.
            (work / "Counterexample.lean").write_text(f"""import ServerHandoffIL
open ServerHandoffIL
def changed : List Nat := {list(altered)}
theorem missingNomination :
    execute false true false false false false false true = some false ∧
    run [false,true,false,false,false,false,false,true] changed.length changed [] = some true := by
  decide
#print axioms missingNomination
""")
            compile_lean(work, "Counterexample", "missingNomination")
        elif altered != baseline:
            raise ValueError("Removing the flush unexpectedly changed the eligibility gate")
        else:
            print("Removing the flush preserved every instruction of the eligibility gate.")
        try:
            probe(work, name)
        except ValueError as error:
            if str(error) != f"{name}: {message}":
                raise
            print("Rejected changed server at", error)
        else:
            raise AssertionError("Changed server passed " + name)

    source.write_text(original)
    check_quota(work, baseline)


def check_quota(work, baseline):
    # Reset the empty-member budget at each field boundary. The downstream
    # decision still sees the same matching protocol and the same nomination.
    source = work / "src/csharp/Negotiation.cs"
    original = source.read_text()
    start = "public void Upgrade(ReadOnlySpan<char> list, string? supported) {"
    if original.count(start) != 1:
        raise ValueError("Missing Upgrade accumulator")
    source.write_text(original.replace(start, start + "\n            emptyProtocols = 0;"))
    subprocess.run(["dotnet", "build", "-c", "Release"], cwd=work / CHECKS, check=True, timeout=180)
    if gate(work / OUT / "Http11.dll") != baseline:
        raise AssertionError("Unexpected change to server eligibility")
    print("Resetting the quota preserved every instruction in the server eligibility helper.")
    upgrade_quota.export(work, ROOT / OUT / "Http11.dll", work / OUT / "Http11.dll")
    for module in ("Policy", "Selector", "Sections", "StrictLine", "SectionWire", "FieldWire",
                   "HandoffDecision", "UpgradeFields", "UpgradeControl", "UpgradeBytes",
                   "UpgradeIL", "QuotaBytes"):
        if module not in ("UpgradeBytes", "QuotaBytes"):
            directory = "conformance" if module == "UpgradeControl" else "lean"
            shutil.copy(ROOT / directory / (module + ".lean"), work)
        compile_lean(work, module)
    shutil.copy(ROOT / "lean/UpgradeQuotaIL.lean", work)
    compile_lean(work, "UpgradeQuotaIL", "UpgradeQuotaIL.decoded", "UpgradeQuotaIL.counts",
                 "UpgradeQuotaIL.many", "UpgradeQuotaIL.agreement", "UpgradeQuotaIL.lostQuota")

    name = "fields.empty.17.split width=1"
    for module, flag, message in (
        (handoff, "--handoff", "expected failed, got 101"),
        (server_handoff, "--server-handoff", "wrong HTTP handler count"),
    ):
        def label(case):
            return case.name if module is server_handoff else case[0]

        command = ["dotnet", str(work / OUT / "Checks.dll"), flag]
        previous = [case for case in module.schedules() if not label(case).startswith("fields.")]
        print(flag, "quota reset passed", module.check(command, previous), "earlier schedules.")
        [row] = [case for case in module.field_cases() if label(case) == name]
        module.check(["dotnet", str(ROOT / OUT / "Checks.dll"), flag], [row])
        try:
            module.check(command, [row])
        except ValueError as error:
            if str(error) != f"{name}: {message}":
                raise
            print(flag, "rejected quota reset at", error)
        else:
            raise AssertionError("Missed per-line quota reset in " + flag)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as path:
        check(Path(path))
