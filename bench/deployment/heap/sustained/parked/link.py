"""Keep the shipping checks intact. Bind only the experimental retry to First.lean."""
import json
from pathlib import Path
import shutil
import subprocess

from verification import body, eof_path, head_path
from verification.body import Body, VALUE_TASK
from verification.head_path import READ, MEMORY, SPAN
from .build import ARMS, change

FILL = f"Wire::{VALUE_TASK} Fill()"
FILL_BLOCK = f"ldarg this\ncall {FILL}\nawait {VALUE_TASK}"
NEXT = VALUE_TASK + "`1[System.Nullable`1[System.UInt32]]"
TRANSFER = (f"Wire::{NEXT} ProcessRequest(System.Threading.CancellationTokenSource, "
            "System.Func`1[ServerApplication], UInt32, System.Threading.CancellationTokenRegistration)")


def reader(folder):
    source = body.INSPECT.parents[3]
    for file in ("BufferedLine.cs", "Inspect.csproj"):
        shutil.copy(source / file, folder)
    key = '"RequestOnce" or "RequestLine" or "ReadRequestAsync"'
    (folder / "Program.cs").write_text(change((source / "Program.cs").read_text(), key,
                                               '"ProcessRequest" or "Fill" or ' + key))
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"], cwd=folder, check=True)
    return folder / "bin/Release/net11.0/Inspect.dll"


def runtime(dll, inspect, split):
    methods = ["Session", "RequestLine", "Fill"]
    if split:
        methods.append("ProcessRequest")
    for name in methods:
        data = json.loads(subprocess.check_output(["dotnet", inspect, "--async-body", name, dll]))
        if (data["layout"] != "runtime" or data["declaration"]["name"] != name
                or data["body"]["token"] != data["declaration"]["token"]):
            raise ValueError(f"expected runtime async in {name}")


def shipping(work, folder, inspect):
    # Document which existing connections fail. An unexpected rejection
    # (or a new success) needs review, even on an experimental build.
    failures = {("lift", "head"): "Session: expected ldc at 125, found call",
                ("split", "head"): "max() iterable argument is empty",
                ("split", "EOF"): "not enough values to unpack (expected 2, got 0)"}
    for name in ARMS:
        dll = work / "sources" / name / "jit/Http11.dll"
        runtime(dll, inspect, name == "split")
        for label, run in (("head", lambda p: head_path.extract(body.INSPECT, dll, p)),
                           ("EOF", lambda p: eof_path.extract(dll, p))):
            error = None
            try:
                run(folder / f"{name}{label}.lean")
            except ValueError as ex:
                error = str(ex)
            print(name, label, error or "extracted")
            if error != failures.get((name, label)):
                raise ValueError("review the shipping extractor results")


def retry(dll, inspect):
    session = Body(dll)
    first = session.only(FILL)
    session.match(first - 2, f"""callvirt System.Threading.CancellationTokenSource::Void CancelAfter(System.TimeSpan)
        {FILL_BLOCK}
        leave.s""")
    call = session.only(TRANSFER)
    if call <= first:
        raise ValueError("unexpected call order")
    session.match(call - 5, f"""ldarg this
        ldarg System.Threading.CancellationTokenSource timeout
        ldarg System.Func`1[ServerApplication] createApplication
        ldloc System.UInt32 used
        ldloc System.Threading.CancellationTokenRegistration wake
        call {TRANSFER}
        await {NEXT}""")

    line = Body(dll, "RequestLine")
    line.match(0, f"""ldarg this
        call Wire::{VALUE_TASK}`1[{MEMORY}] LineBytes()
        await {VALUE_TASK}`1[{MEMORY}]""")
    if any(r["symbol"] == FILL for r in line.rows):
        raise ValueError("unexpected prefetch inside RequestLine")

    process = Body(dll, "ProcessRequest", inspect=inspect)
    first, second, field = [i for i, r in enumerate(process.rows) if r["symbol"] == READ]
    refill = any(r["symbol"] == FILL for r in process.rows)
    if refill and not first < process.only(FILL) < second:
        raise ValueError("refill outside retry")
    read = f"""ldarg this
        ldc 1
        call {READ}
        await {VALUE_TASK}`1[{MEMORY}]
        stloc {MEMORY} line"""
    middle = FILL_BLOCK + "\n" if refill else ""
    block = process.match(first - 2, f"""{read}
        ldloca {MEMORY} line
        call {MEMORY}::Boolean get_IsEmpty()
        brfalse.s
        {middle}{read}
        ldloca {MEMORY} line
        call {MEMORY}::{SPAN} get_Span()
        call Wire::System.ValueTuple`3[System.String,System.String,System.Int32] ParseRequestLine({SPAN})""")
    if block[7]["targets"] != [block[-3]["start"]] or process.rows[field]["start"] <= block[-1]["start"]:
        raise ValueError("unexpected replacement line branch")
    return refill


def prove(dll, inspect, expected):
    refill = retry(dll, inspect)
    if refill != expected:
        raise ValueError("unexpected refill")
    claim = ("∀ i l b, outcome actual i l b = spec l b := fun i l b => (exactAfter i l b).2.2"
             if expected else "outcome actual true 0 0 ≠ spec 0 0 := by decide")
    proof = Path(__file__).with_name("First.lean").read_text() + f"""
open ParkedHead
def actual : Arm := if {str(refill).lower()} then .split else .skipRetry
example : {claim}
"""
    subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], input=proof, text=True, check=True)
