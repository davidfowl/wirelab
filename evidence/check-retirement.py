"""Inspect terminal ownership instructions, prove the extracted layout and run three controls."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"
OUTPUT = Path("tests/library/csharp/bin/Release/net11.0")
STATE = "Http11.ClientConnection::Int32 state"
CAS = "System.Threading.Interlocked::Int32 CompareExchange(Int32 ByRef, Int32, Int32)"
GET = "System.Runtime.CompilerServices.TaskAwaiter`1[Http11.ClientHandoff]::Http11.ClientHandoff GetResult()"


def inspect(name, assembly):
    return json.loads(subprocess.check_output(["dotnet", INSPECT, name, assembly]))


def number(row):
    match = re.fullmatch(r"ldc\.i4\.([0-8])", row["name"])
    if not match:
        raise ValueError("expected a small state constant")
    return int(match[1])


def extract(assembly):
    release = inspect("DisposeAsync", assembly)
    r = release["rows"]
    dispose, skip = number(r[2]), number(r[4])
    if ([(i["name"], i["symbol"]) for i in r] != [
        ("ldarg.0", None), ("ldflda", STATE), (f"ldc.i4.{dispose}", None),
        ("call", "System.Threading.Interlocked::Int32 Exchange(Int32 ByRef, Int32)"),
        (f"ldc.i4.{skip}", None), ("beq.s", None), ("ldarg.0", None),
        ("ldfld", "Http11.ClientConnection::System.IO.Stream transport"),
        ("callvirt", "System.IO.Stream::System.Threading.Tasks.ValueTask DisposeAsync()"),
        ("ret", None), ("ldloca.s", None), ("initobj", "System.Threading.Tasks.ValueTask"),
        ("ldloc.0", None), ("ret", None)]
        or r[5]["targets"] != [r[10]["start"]] or bytes.fromhex(release["bytes"])[r[10]["end"]-1] != 0):
        raise ValueError("unexpected disposal branch")

    handoff = inspect("HandoffAsync", assembly)
    rows, code = handoff["rows"], bytes.fromhex(handoff["bytes"])
    start, = [i for i, row in enumerate(rows) if row["symbol"] == GET]
    b = rows[start:start+21]
    entries = handoff["roots"] + [t for row in rows for t in row["targets"]]
    # A branch into the middle of this block could bypass the token sample
    # or overwrite the handoff slot even when the exchange lost ownership.
    names = [i["name"] for i in b]
    for i in (10, 11, 13):
        names[i] = "constant"
    if names != ("call stloc.3 ldarg.0 ldfld callvirt stloc.s ldloca.s call ldloc.1 ldflda "
                 "constant constant call constant beq.s ldstr newobj throw ldarg.0 ldloc.3 stfld").split():
        raise ValueError("missing handoff checkpoint")
    if (not re.fullmatch(r"Http11\.ClientConnection\+<HandoffAsync>d__\d+::System.Threading.CancellationTokenSource <timeout>5__\d+", b[3]["symbol"])
            or b[4]["symbol"] != "System.Threading.CancellationTokenSource::System.Threading.CancellationToken get_Token()"
            or code[b[5]["end"]-1] != code[b[6]["end"]-1]
            or b[7]["symbol"] != "System.Threading.CancellationToken::Void ThrowIfCancellationRequested()"
            or b[9]["symbol"] != STATE or b[12]["symbol"] != CAS
            or b[14]["targets"] != [b[18]["start"]]
            or b[16]["symbol"] != "System.ObjectDisposedException::Void .ctor(System.String)"
            or not re.fullmatch(r"Http11\.ClientConnection\+<HandoffAsync>d__\d+::Http11.ClientHandoff <>7__wrap\d+", b[20]["symbol"])
            or any(b[0]["start"] <= t < b[18]["start"] or b[18]["start"] < t < b[-1]["end"] for t in entries)
            or entries.count(b[18]["start"]) != 1):
        raise ValueError("unexpected handoff control flow")
    return dispose, skip, number(b[10]), number(b[11]), number(b[13])


def prove(work, params, reject=False):
    values = ", ".join(map(str, params))
    (work / "Extracted.lean").write_text(f"""import Retirement
open Retirement
def actual : Layout := ⟨{values}⟩
theorem validated : Valid actual := by unfold Valid; decide
theorem ownership (xs : List Claim) : run actual 1 xs = winners xs :=
  firstOwner actual validated xs
#print axioms ownership
""")
    result = subprocess.run(["lean", "Extracted.lean"], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                            capture_output=True, text=True, timeout=45)
    if reject:
        if not result.returncode or "proved that the proposition" not in result.stdout:
            raise RuntimeError("expected a false layout proposition\n" + result.stdout)
    elif result.returncode or "'ownership' depends on axioms: [propext]" not in result.stdout:
        raise RuntimeError(result.stdout + result.stderr)
    print("Lean", "rejected" if reject else "validated", params)


def run(root, failure=None):
    test = subprocess.run(["dotnet", root / OUTPUT / "Checks.dll", "retirement"],
                          capture_output=True, text=True, timeout=45)
    if failure is None:
        test.check_returncode()
        print(test.stdout.strip())
    elif not test.returncode or failure not in test.stderr:
        raise RuntimeError(test.stdout + test.stderr)
    else:
        print("Public adapter caught", failure)


def control(work, name, file, old, new, failure):
    root = work / name
    root.mkdir()
    shutil.copy(ROOT / "global.json", root)
    for path in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / path, root / path, ignore=shutil.ignore_patterns("bin", "obj"))
    path = root / "src/csharp" / file
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError("expected one mutation site")
    path.write_text(text.replace(old, new))
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "--disable-build-servers",
                    "-p:UseSharedCompilation=false"], cwd=root, check=True, timeout=240)
    assembly = root / OUTPUT / "Http11.dll"
    if name == "ignore":
        try:
            extract(assembly)
        except ValueError as error:
            if str(error) != "missing handoff checkpoint":
                raise
            print("CIL rejected a missing handoff checkpoint.")
        else:
            raise RuntimeError("missed cancellation omission")
    else:
        prove(work, extract(assembly), reject=name == "busy")
    run(root, failure)


def main(work):
    shutil.copy(ROOT / "lean/Retirement.lean", work)
    subprocess.run(["lean", "-o", "Retirement.olean", "Retirement.lean"], cwd=work, check=True)
    assembly = ROOT / OUTPUT / "Http11.dll"
    print("Http11.dll", sha256(assembly.read_bytes()).hexdigest())
    prove(work, extract(assembly))
    run(ROOT)
    control(work, "busy", "ClientHandoff.cs", "ref state, Closed, Busy", "ref state, Busy, Busy",
            "HTTP disposed the transferred stream")
    control(work, "ignore", "ClientHandoff.cs",
            "timeout.Token.ThrowIfCancellationRequested();\n            // DisposeAsync", "// DisposeAsync",
            "Reported success after cancellation")
    control(work, "mask", "ClientConnection.cs", "RetirementError = error;", "RetirementError = error; throw;",
            "IOException: close failed")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        main(Path(directory))
