"""Check only the disposable WriteError variant. The shipping decoder stays unchanged."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent), str(ROOT)]
import check_eof
import session
import variant
import wire
from verification import head_path

# Change only the tail of the outer instruction pattern in a temporary
# copy. Keep the stock filters, status selection and cut theorem.
TEXT_CALL = "[23,40] ++ start ++ [114] ++ empty ++ [40] ++ concat ++ [40] ++ write"
BYTE_CALL = "[40] ++ write"
CHANGES = {
    "status": ("Server.cs", "WriteError(ex is Rejection r ? r.Status : 400)",
               "WriteError(ex is Rejection r ? r.Status : 401)", "EOFIL.recognizes"),
    "getter": ("Server.cs", "int Status => status;", "int Status => status + 1;", "WriterIL.getter"),
    "close": ("Http11/ErrorWriter.cs", "Start(status, close: true)", "Start(status, close: false)",
              "WriterIL.closes"),
    "length": ("Http11/ErrorWriter.cs", "Content-Length: 0", "Content-Length: 1", "WriterIL.emptyLength"),
    "discard": ("Server.cs", "await WriteError(", "_ = WriteError(", None),
}


def build(project, name):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-v:q"], cwd=project, check=True, timeout=240)
    return project / f"bin/Release/net11.0/{name}.dll"


def lean(work, module, failure=None):
    env = dict(os.environ, LEAN_PATH=os.pathsep.join(map(str, (work, work.parent))))
    result = subprocess.run(["lean", "-o", f"{module}.olean", f"{module}.lean"], cwd=work,
                            env=env, capture_output=True, text=True, timeout=180)
    output = result.stdout + result.stderr
    if failure:
        # A compiler error elsewhere is not evidence that this check fired.
        if result.returncode == 1 and any(f"'{failure}'" in line and "sorryAx" in line
                                          for line in output.splitlines()):
            print("Rejected by", failure, flush=True)
            return
    elif not result.returncode and "sorry" not in output:
        return
    raise ValueError(output)


def verify(work, inspector, reader, dll, change):
    work.mkdir()
    print(change, dll.name, hashlib.sha256(dll.read_bytes()).hexdigest(), flush=True)
    try:
        session.extract(inspector, dll, work / "EOFBytes.lean")
    except ValueError as error:
        if change != "discard" or str(error) != "unexpected WriteError await":
            raise
        print("Rejected discarded ValueTask before Lean", flush=True)
        return
    if change == "discard":
        raise ValueError("accepted a discarded write")
    head_path.extract(inspector, dll, work / "HeadBytes.lean")
    with (work / "WriterBytes.lean").open("x") as output:
        subprocess.run(["dotnet", reader, dll], stdout=output, check=True, timeout=60)
    shutil.copy(ROOT / "lean/EOFIL.lean", work)
    variant.replace(work / "EOFIL.lean", TEXT_CALL, BYTE_CALL)
    shutil.copy(ROOT / "lean/HeadEOF.lean", work)
    shutil.copy(HERE / "WriterIL.lean", work)
    for module in ("EOFBytes", "HeadBytes", "WriterBytes", "EOFIL", "HeadEOF", "WriterIL"):
        witness = CHANGES[change][3] if change in CHANGES else None
        if witness and witness.startswith(module + "."):
            lean(work, module, witness)
            return
        lean(work, module)
    if change != "baseline":
        raise ValueError(f"missed control {change}")
    print(dll.name, "passed EOFIL, HeadEOF and WriterIL", flush=True)


def case(tmp, inspector, reader, change):
    lib = variant.prepare(tmp / change, True)
    src = lib.parent
    # The fixture normally excludes Http11/**. Both projects compile the
    # same file, including any deliberately changed bytes in this copy.
    variant.replace(src / "Direct.csproj", "</Project>",
                    '<ItemGroup><Compile Include="Http11/ErrorWriter.cs" /></ItemGroup>\n</Project>')
    if change in CHANGES:
        path, old, new, _ = CHANGES[change]
        variant.replace(src / path, old, new)
    direct = build(src, "Direct")
    verify(tmp / f"{change}-Direct", inspector, reader, direct, change)
    if change != "discard":
        wire.check(direct, change)
    if change == "baseline":
        verify(tmp / "library", inspector, reader, build(lib, "Http11"), change)


def run(tmp, jobs):
    inspector = check_eof.inspector(tmp)
    project = tmp / "reader"
    project.mkdir()
    for file in ("Reader.cs", "Reader.csproj"):
        shutil.copy(HERE / file, project)
    reader = build(project, "Reader")
    for module in ("Chunks", "Writes", "ChunkStream"):
        shutil.copy(ROOT / "lean" / f"{module}.lean", tmp)
        lean(tmp, module)
    case(tmp, inspector, reader, "baseline")
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        tasks = [pool.submit(case, tmp, inspector, reader, change) for change in CHANGES]
        for task in tasks:
            task.result()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=2, choices=range(1, 5))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder).resolve(), args.jobs)
