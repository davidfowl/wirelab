"""Check the shipping Release assemblies and five independently rebuilt controls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "verification/error_writer"
sys.path.insert(0, str(ROOT))
from verification import eof_path, head_path
from verification.error_writer import wire

CHANGES = {
    "status": ("Server.cs", "WriteError(ex is Rejection r ? r.Status : 400)",
               "WriteError(ex is Rejection r ? r.Status : 401)", "EOFIL.recognizes"),
    "getter": ("Server.cs", "int Status => status;", "int Status => status + 1;", "WriterIL.getter"),
    "close": ("ResponseBuffer.cs", "Start(status, close: true)", "Start(status, close: false)",
              "WriterIL.closes"),
    "length": ("ResponseBuffer.cs", "Content-Length: 0", "Content-Length: 1", "WriterIL.emptyLength"),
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


def verify(work, reader, dll, change):
    work.mkdir()
    print(change, dll.name, hashlib.sha256(dll.read_bytes()).hexdigest(), flush=True)
    try:
        eof_path.extract(dll, work / "EOFBytes.lean")
    except ValueError as error:
        if change != "discard" or str(error) != "unexpected WriteError await":
            raise
        print("Rejected discarded ValueTask before Lean", flush=True)
        return
    if change == "discard":
        raise ValueError("accepted a discarded write")
    head_path.extract(eof_path.INSPECT, dll, work / "HeadBytes.lean")
    with (work / "WriterBytes.lean").open("x") as output:
        subprocess.run(["dotnet", reader, dll], stdout=output, check=True, timeout=60)
    for module in ("EOFIL", "HeadEOF", "WriterIL"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
    for module in ("EOFBytes", "HeadBytes", "WriterBytes", "EOFIL", "HeadEOF", "WriterIL"):
        witness = CHANGES[change][3] if change in CHANGES else None
        if witness and witness.startswith(module + "."):
            lean(work, module, witness)
            return
        lean(work, module)
    if change != "baseline":
        raise ValueError(f"missed control {change}")
    print(dll.name, "passed EOFIL, HeadEOF and WriterIL", flush=True)


def case(tmp, reader, change):
    src = ROOT / "src/csharp"
    if change in CHANGES:
        src = shutil.copytree(src, tmp / change, ignore=shutil.ignore_patterns("bin", "obj"))
        path, old, new, _ = CHANGES[change]
        file = src / path
        original = file.read_text()
        if original.count(old) != 1:
            raise ValueError(f"expected one {old!r} in {path}")
        file.write_text(original.replace(old, new))
    direct = build(src, "Direct")
    verify(tmp / f"{change}-Direct", reader, direct, change)
    if change != "discard":
        wire.check(direct, change)
    if change == "baseline":
        verify(tmp / "library", reader, build(src / "Http11", "Http11"), change)


def run(tmp, jobs, tested=None):
    shutil.copy(ROOT / "global.json", tmp)
    ignore = shutil.ignore_patterns("bin", "obj")
    inspector = shutil.copytree(ROOT / "verification/inspect", tmp / "inspect", ignore=ignore)
    eof_path.INSPECT = build(inspector, "Inspect")
    project = shutil.copytree(HERE, tmp / "reader", ignore=ignore)
    reader = build(project, "Reader")
    for module in ("LocalIL", "Chunks", "Writes", "ChunkStream"):
        shutil.copy(ROOT / "lean" / f"{module}.lean", tmp)
        lean(tmp, module)
    if tested is not None:
        # Keep the server bytes from the conformance run. Only build the
        # metadata readers and proof dependencies in this mode.
        from evidence.dotnet_build.check import tested_library
        root, record = tested
        dll = tested_library(root, record)
        verify(tmp / "library", reader, dll, "baseline")
        tested_library(root, record)
        return
    case(tmp, reader, "baseline")
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        tasks = [pool.submit(case, tmp, reader, change) for change in CHANGES]
        for task in tasks:
            task.result()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=2, choices=range(1, 5))
    parser.add_argument("--tested-kit", type=Path, help="check only the saved .NET server library")
    parser.add_argument("--record", type=Path, help="result from evidence/dotnet_build/check.py --servers")
    args = parser.parse_args()
    if bool(args.tested_kit) != bool(args.record):
        parser.error("use --tested-kit and --record together")
    tested = (args.tested_kit.resolve(), json.loads(args.record.read_bytes())) if args.tested_kit else None
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder).resolve(), args.jobs, tested)
