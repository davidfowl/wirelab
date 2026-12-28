"""Connect the small writer's actual free-space operand to the Lean selector."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.csharp.idle_buffers.capacity.build import HERE as CAPACITY
from verification import outbound
from verification.body import Body
from verification.head_path import MEMORY, SPAN
from ...check import build, PROGRESS, ROOT
from ..edit import apply, PIN
from .check import measured
from .run import BUILDS, artifacts

HERE = Path(__file__).parent
SELECT = "Wire::BodyWrite SelectWrite(BodyPlan, Boolean, Int32, Int32)"
OUTPUT = "Wire::ResponseBuffer output"
FREE = "Wire+ResponseBuffer::Int32 get_Free()"
COUNT = "Wire+ResponseBuffer::Int32 get_Count()"
MAX = "System.Math::Int32 Max(Int32, Int32)"


def inspector(folder):
    folder.mkdir()
    for name in ("Inspect.csproj", "BufferedLine.cs", "Program.cs"):
        shutil.copy(ROOT / "verification/inspect" / name, folder)
    path = folder / "Program.cs"
    text = path.read_text()
    anchor = "static bool IsAsyncSelector(string name) => name is"
    if text.count(anchor) != 1:
        raise ValueError("review the inspector's async selector")
    path.write_text(text.replace(anchor, anchor + ' "DispatchAsync" or'))
    build(folder, folder / "bin")
    return folder / "bin/Inspect.dll"


def control(folder):
    folder.mkdir()
    files = ["global.json", "Directory.Build.props", "src/csharp"]
    archive = subprocess.check_output(["git", "archive", PIN, *files])
    subprocess.run(["tar", "-x"], cwd=folder, input=archive, check=True)
    apply(folder)
    path = folder / "src/csharp/Application.cs"
    text = path.read_text()
    before = "Math.Max(output.Free, Limits.LineBytes - output.Count)"
    if text.count(before) != 1:
        raise ValueError("review placement call")
    path.write_text(text.replace(before, "Math.Max(output.Free, Limits.LineBytes - 1 - output.Count)"))
    build(folder / "src/csharp/Http11", folder / "library")
    return folder / "library/Http11.dll"


def boundaries(folder, assemblies):
    folder.mkdir()
    template = (ROOT / PROGRESS / "Progress.csproj").read_text()
    reference = '<ProjectReference Include="$(Library)" />'
    if template.count(reference) != 1:
        raise ValueError("review Progress project")
    (folder / "Boundary.csproj").write_text(template.replace(
        reference, '<Reference Include="Http11" HintPath="Http11.dll" />'))
    shutil.copy(CAPACITY / "Boundary.cs.in", folder / "Boundary.cs")
    shutil.copy(assemblies["stock"], folder)
    # Report the altered build's first wrong write count as a normal exit.
    (folder / "Program.cs").write_text("""try
{
    await Boundary.Check();
    return 0;
}
catch (InvalidDataException error)
{
    Console.WriteLine(error.Message);
    return 1;
}
""")
    build(folder, folder / "bin")
    for name, assembly in assemblies.items():
        shutil.copy(assembly, folder / "bin")
        result = subprocess.run(["dotnet", folder / "bin/Boundary.dll"], timeout=30,
                                stdout=subprocess.PIPE, text=True)
        if name == "control":
            if result.returncode != 1 or "size=8095, reuse=False, generate=False: expected 1 writes, got 2" not in result.stdout:
                raise ValueError("missed exact-fit control", result.stdout)
            print("control", result.stdout.strip())
        else:
            if result.returncode:
                raise ValueError(name, result.stdout)
            print(name, "20 boundary cases passed")


def site(method, small):
    call = method.only(SELECT, "call")
    start = call - (9 if small else 3)
    # Match the inputs on the stack. Lean gets the raw bytes for the fourth
    # argument and the call, including the effective budget from the compiler.
    method.match(start - 4, f"""
        ldloc Wire+BodyPlan plan
        ldloc System.Boolean chunked
        ldarga.s {MEMORY} data
        call {MEMORY}::Int32 get_Length()
        ldarg this
        ldflda {OUTPUT}
        call {FREE}
    """)
    load = method.token(start + 1, OUTPUT)
    free = method.token(start + 2, FREE)
    count = maximum = []
    if small:
        count = method.token(call - 3, COUNT)
        maximum = method.token(call - 1, MAX)
    select = method.token(call, SELECT)
    end = method.rows[call]["end"]
    tail = method.match(call + 1, f"""
        stloc Wire+BodyWrite placement
        ldloc Wire+BodyWrite placement
        ldc 1
        bne.un.s
        ldarg this
        ldflda {OUTPUT}
        ldarga.s {MEMORY} data
        call {MEMORY}::{SPAN} get_Span()
        call Wire+ResponseBuffer::Void Append({SPAN})
    """)
    if tail[3]["targets"] != [tail[-1]["end"]]:
        raise ValueError("branch must skip exactly the append")
    method.closed(method.rows[start - 4]["start"], tail[-1]["end"])
    code = method.code(method.rows[start]["start"], end)
    return f"⟨{code}, {load}, {free}, {count}, {maximum}, {select}⟩"


def prove(folder, selector, sites):
    for name in ("Policy", "Outbound", "BodyWrite"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), folder)
    shutil.copy(CAPACITY / "Capacity.lean", folder)
    shutil.copy(HERE / "Caller.lean", folder)
    outbound.translate(ROOT / "src/rattle/outbound/src/lib.rt", folder / "OutboundSpec.lean")
    (folder / "BodyWriteBytes.lean").write_text(f"def BodyWriteBytes.cil : List Nat := {list(selector)}\n")
    with (folder / "Observed.lean").open("w") as out:
        print("import Caller\nnamespace Caller", file=out)
        for name, value in sites.items():
            print(f"def site_{name} : Site := {value}", file=out)
            expected = {"stock": "some false", "read": "some false",
                        "writer": "some true", "both": "some true", "control": "none"}[name]
            print(f"theorem check_{name} : decode site_{name} = {expected} := by decide", file=out)
        for left, right in (("stock", "writer"), ("read", "both")):
            print(f"""theorem pair_{left} (capacity count plan size : Nat) (chunks : Bool)
    (small : capacity ≤ 8192) :
    dispatch site_{right} capacity count plan size chunks =
      dispatch site_{left} 8192 count plan size chunks :=
  same _ _ check_{left} check_{right} capacity count plan size chunks small
#print axioms pair_{left}""", file=out)
        print("end Caller", file=out)
    for name in ("Policy", "OutboundSpec", "Outbound", "BodyWriteBytes", "BodyWrite", "Capacity", "Caller", "Observed"):
        result = subprocess.run(["lean", "-DwarningAsError=true", "-o", name + ".olean", name + ".lean"],
                                cwd=folder, env=dict(os.environ, LEAN_PATH=str(folder)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
        print(result.stdout, end="")
        if result.returncode or "sorryAx" in result.stdout:
            raise ValueError(f"Lean failed in {name}")


def verify(root, folder):
    pins = measured(root)
    inspect = inspector(folder / "inspect")
    assemblies = {name: root / name / "jit/Http11.dll" for name in BUILDS}
    assemblies["control"] = control(folder / "control")
    selectors = {outbound.csharp(path, "body-write") for path in assemblies.values()}
    if len(selectors) != 1:
        raise ValueError("different selector")
    sites = {}
    for name, path in assemblies.items():
        method = Body(path, "DispatchAsync", inspect=inspect)
        sites[name] = site(method, name in ("writer", "both", "control"))
    prove(folder, selectors.pop(), sites)
    boundaries(folder / "boundary", assemblies)
    if artifacts(root) != pins:
        raise ValueError("artifacts changed")
    print("Four calls checked. The compiled 8191 control kept SelectWrite and failed the caller rule.")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify(Path(sys.argv[1]).resolve(), Path(temp))
