"""Check each compiled fixture and the public libraries against the same EOF obligations."""
import argparse
from hashlib import sha256
from importlib import import_module
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from verification import body, eof_path, head_path
from ..build import ROOT
from . import handoff
from .build import BUILDS

writer = import_module("evidence.check-error-writer")
REJECT = {"branch": "unexpected empty-line branch", "commit": "unexpected committed initialization",
          "resume": "unexpected nullable return branch"}


def check(dll, name, target, reader):
    print(name, dll.name, sha256(dll.read_bytes()).hexdigest(), flush=True)
    target.mkdir()
    if name == "stock":
        head_path.extract(eof_path.INSPECT, dll, target / "HeadBytes.lean")
        eof_path.extract(dll, target / "EOFBytes.lean")
        head, proof = "HeadBytes", "HeadEOF"
        shutil.copy(ROOT / "lean/HeadEOF.lean", target)
    else:
        try:
            handoff.extract(dll, target / "SplitBytes.lean")
        except ValueError as ex:
            if name not in REJECT or str(ex) != REJECT[name]:
                raise
            print(name, "rejected by inspector:", ex, flush=True)
            return
        if name in REJECT:
            raise ValueError(f"accepted {name}")
        eof_path.extract_split(dll, target / "EOFBytes.lean")
        head, proof = "SplitBytes", "SplitHead"
        shutil.copy(Path(__file__).with_name("SplitHead.lean"), target)
    with (target / "WriterBytes.lean").open("x") as stream:
        subprocess.run(["dotnet", reader, dll], stdout=stream, check=True, timeout=60)
    for module in ("EOFIL", "WriterIL"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), target)
    for module in ("EOFBytes", head, "WriterBytes", "EOFIL", "WriterIL", proof):
        if name == "filter" and module == "EOFIL":
            writer.lean(target, module, "EOFIL.translates")
            return
        if name == "omit" and module == proof:
            writer.lean(target, module, "SplitHead.retryIdle")
            return
        writer.lean(target, module)
    print(name, dll.name, "passed", proof, "EOFIL and WriterIL", flush=True)


def verify(work, folder, native, jit):
    for module in ("LocalIL", "Chunks", "Writes", "ChunkStream"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), folder)
        writer.lean(folder, module)
    inspector = shutil.copytree(ROOT / "verification/inspect", folder / "inspect",
                                ignore=shutil.ignore_patterns("bin", "obj"))
    body.INSPECT = eof_path.INSPECT = writer.build(inspector, "Inspect")
    project = shutil.copytree(ROOT / "verification/error_writer", folder / "reader",
                              ignore=shutil.ignore_patterns("bin", "obj"))
    reader = writer.build(project, "Reader")
    normal = body.Body(work / "split/Direct.dll").raw
    altered = body.Body(work / "resume/Direct.dll").raw
    if [(a, b) for a, b in zip(normal, altered, strict=True) if a != b] != [(0x2D, 0x2C)]:
        raise ValueError("expected just brtrue.s to brfalse.s")
    for name in BUILDS:
        check(work / name / "Direct.dll", name, folder / name, reader)
        if name in ("stock", "split"):
            check(work / name / "library/Http11.dll", name, folder / (name + "-library"), reader)
    for extra, label in ((jit, "jit"), (native, "native-input")):
        if extra:
            check(extra, "split", folder / label, reader)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--native-input", type=Path)
    parser.add_argument("--jit", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(dir=args.work.resolve()) as tmp:
        verify(args.work.resolve(), Path(tmp), args.native_input, args.jit)
