"""Compare the two CONNECT operands from the .NET 11 library with a rebuilt control."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance import handoff, tunnel
from verification.body import INSPECT, Body
from verification.blood_handoff import compile_lean

PROJECT = Path("tests/library/csharp")
OUTPUT = PROJECT / "bin/Release/net11.0"


def extract(assembly):
    def inspect(method):
        return json.loads(subprocess.check_output(["dotnet", INSPECT, method, assembly]))

    public = inspect("OpenTunnelToAsync")["rows"]
    if ([r["name"] for r in public] != "ldarg.1 ldstr call ldarg.0 ldarg.1 ldnull ldarg.2 ldnull call ret".split()
            or " HandoffAsync(" not in public[-2]["symbol"]):
        raise ValueError("unexpected CONNECT entry point")
    caller = Body(assembly, "HandoffAsync")
    prepare = "Wire::Void PrepareSwitch(System.String, System.String, System.String)"
    caller.match(caller.only(prepare) - 5, f"""
        ldloc Wire wire
        ldarg this
        ldfld Http11.ClientConnection::System.String authority
        ldarg System.String target
        ldarg System.String protocol
        callvirt {prepare}""")
    if caller.writes("System.String target") or caller.writes("System.String protocol"):
        raise ValueError("unexpected PrepareSwitch arguments")

    method = inspect("PrepareSwitch")
    raw = bytes.fromhex(method["bytes"])
    rows = {r["start"]: r for r in method["rows"]}
    # Pinned Release layout. Follow the two null-protocol edges to the
    # length/Host checks, the CONNECT writer and the shared Host serializer.
    if (raw[:11] != bytes.fromhex("052C03032B01040A052D53")
            or raw[11] != 6 or raw[35:37] != bytes.fromhex("0617")
            or rows[37]["symbol"] != "Wire::Boolean Host(System.String, Boolean)"
            or rows[33]["targets"] != [44] or rows[42]["targets"] != [55]
            or rows[54]["name"] != "throw" or rows[89]["targets"] != [299]
            or rows[84]["symbol"] != "Wire+ResponseBuffer::Void AsciiText(System.String)"
            or rows[328]["symbol"] != "Host" or rows[334]["name"] != "ldc.i4.0"
            or rows[335]["symbol"] != "Wire+ResponseBuffer::Void Field(System.String, System.String, Int32)"
            or any(r["name"].startswith(("stloc", "starg", "ldloca", "ldarga"))
                   for at, r in rows.items() if 7 < at < 335 and not 94 <= at < 299)
            or any(rows[at]["name"] not in ("ldloc.0", "ldarg.1", "ldarg.2") for at in (83, 333))):
        raise ValueError("unexpected CONNECT serializer layout")
    return raw[83], raw[333]


def prove(work, root, changed):
    line, host = extract(root / OUTPUT / "Http11.dll")
    print("CIL CONNECT line and Host loads", line, host)
    (work / "ConnectLoads.lean").write_text(f"def lineOp : Nat := {line}\ndef hostOp : Nat := {host}\n")
    compile_lean(work, "ConnectLoads")
    body = (ROOT / "lean/ConnectDestination.lean").read_text()
    claim = ("∀ p d, p ≠ d → pair p d ≠ (some d, some d) := by intro p d h; simp [pair, load, lineOp, hostOp, h]"
             if changed else "Correct := by intro p d; rfl")
    (work / "ConnectDestination.lean").write_text(body + f"""
open ConnectDestination
theorem operands : {claim}
#print axioms operands
""")
    compile_lean(work, "ConnectDestination", "operands", "ConnectDestination.indistinguishable")


def check(work):
    prove(work, ROOT, False)
    for folder in (Path("src/csharp"), PROJECT):
        shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("bin", "obj"))
    source = work / "src/csharp/SwitchReader.cs"
    original = 'output.Field("Host", authority, 0);'
    if source.read_text().count(original) != 1:
        raise ValueError("missing Host serializer")
    source.write_text(source.read_text().replace(original, 'output.Field("Host", defaultAuthority, 0);'))
    subprocess.run(["dotnet", "build", "-c", "Release"], cwd=work / PROJECT, check=True)
    prove(work, work, True)
    command = ["dotnet", str(work / OUTPUT / "Checks.dll")]
    print("Changed serializer passed", handoff.check([*command, "--handoff"]), "existing handoff schedules")
    try:
        tunnel.observe(command, tunnel.Case("origin.test:443", 200))
    except ValueError as error:
        if "request differs" not in str(error):
            raise
        print("Distinct destination rejected the changed serializer.", error)
    else:
        raise ValueError("missed proxy Host")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
