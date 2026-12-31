"""Replay the existing head and framing proofs on a verified C# candidate library."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import check, download

ROOT = check.ROOT
HEAD = ("checked", "handled", "noBareLineEnd", "reached")
FRAME = ("meaning", "agreement", "noRequestEof", "conflictingFields", "handoff")


def reports(lines, module, names):
    """Require each proof's own axiom report, even on a successful Lean exit."""
    entries = [line for line in lines if line.startswith(f"'{module}.")]
    if (any("sorryAx" in line for line in lines)
            or [line.split("'")[1] for line in entries] != [f"{module}.{name}" for name in names]):
        raise ValueError(f"incomplete {module} proof reports")
    return entries


def prove(dll, work):
    spec = importlib.util.spec_from_file_location("head_paths", ROOT / "evidence/check-head-paths.py")
    head = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(head)
    lean = work / "lean"
    # HeadPaths builds Policy and Selector in this fresh directory too.
    # Keep the extractor summary separate from the machine-readable receipt.
    with redirect_stdout(sys.stderr):
        paths = head.verify(dll, lean, head.tables(dll))
    subprocess.run([sys.executable, "-B", ROOT / "tools/cil.py", "--selector", dll],
                   cwd=work, check=True, timeout=60)
    subprocess.run([sys.executable, "-B", ROOT / "verification/grant_contract.py",
                    ROOT / "src/rattle/framing/src/lib.rt", "FrameSpec.lean", "--framing"],
                   cwd=lean, check=True, timeout=60)
    shutil.copyfile(ROOT / "lean/FramingBridge.lean", lean / "FramingBridge.lean")
    lines = []
    for name in ("Observed", "FrameSpec", "FramingBridge"):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                                cwd=lean, env=dict(os.environ, LEAN_PATH=str(lean)),
                                check=True, capture_output=True, text=True, timeout=180)
        lines.extend(result.stdout.splitlines())
    return (reports(paths, "HeadPaths", HEAD) + reports(lines, "Observed", ("selectorCorrect",))
            + reports(lines, "FramingBridge", FRAME))


def run(archives, revision):
    digest = (archives / "dotnet.sha256").read_text().strip()
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    with download.verified_builds(archives / "dotnet.zip", "dotnet", revision, digest) as (root, record):
        dll = check.dotnet.tested_library(root, record)
        library = sha256(dll.read_bytes()).hexdigest()
        with TemporaryDirectory() as work:
            axioms = prove(dll, Path(work).resolve())
        if check.dotnet.tested_library(root, record) != dll or sha256(dll.read_bytes()).hexdigest() != library:
            raise ValueError("tested library changed during proof")
    return dict(revision=revision, harness=harness, archive=digest, library=library, axioms=axioms)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--archives", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.archives, args.revision), indent=2))
