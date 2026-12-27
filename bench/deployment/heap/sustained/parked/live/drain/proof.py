"""Recheck the unchanged HTTP obligations on both measured .NET assemblies."""
import argparse
from importlib import import_module
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from verification import eof_path
from ..capture import identity
from .build import ARMS, ROOT
from .report import check_heap, read


def verify(work, tmp):
    ids = check_heap(read(work, "heap"))
    writer = import_module("evidence.check-error-writer")
    shutil.copy(ROOT / "global.json", tmp)
    for name in ("inspect", "error_writer"):
        shutil.copytree(ROOT / "verification" / name, tmp / name, ignore=shutil.ignore_patterns("bin", "obj"))
    eof_path.INSPECT = writer.build(tmp / "inspect", "Inspect")
    reader = writer.build(tmp / "error_writer", "Reader")
    for name in ("LocalIL", "Chunks", "Writes", "ChunkStream"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), tmp)
        writer.lean(tmp, name)
    for arm in ARMS:
        root = work / arm
        before = identity(root)
        if before["library"] != ids[arm][0]:
            raise ValueError("library differs from capture")
        writer.verify(tmp / arm, reader, root / "jit/Http11.dll", "baseline")
        if before != identity(root):
            raise ValueError("changed build")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    with TemporaryDirectory() as tmp:
        verify(parser.parse_args().work.resolve(), Path(tmp))
