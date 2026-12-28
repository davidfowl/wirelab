"""Verify the measured compiler inputs before reusing the existing line proofs."""
import json
import os
from pathlib import Path
from runpy import run_path
from shutil import copy
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.deployment.footprint.first_fill.checked.prove import ROOT
from verification import body, eof_path, head_path, head_reads, request_line
from ..scratch.native.run import artifacts
from .reader import check, require

HERE = Path(__file__).parent


def window_inputs(stock, candidate, work):
    original = head_reads.line_reader(stock)
    expected = head_reads.LISTING.read_text().splitlines()
    lines, reset = head_reads.listing(candidate)
    require(expected[:expected.index("ReadMore")] == lines[:lines.index("ReadMore")] and original == reset,
            "unrelated reader change")
    a, b = (body.Body(dll, "read-path", "ReadMore") for dll in (stock, candidate))
    check(a, b)
    cap = head_reads.line_limit(candidate)
    require(cap == b.number(46) == b.number(86), "window and limit differ")
    (work / "WindowInput.lean").write_text(f"""def WindowInput.room : Nat := {b.number(46)}
def WindowInput.spill : Nat := {b.number(86)}
def WindowInput.cap : Nat := {cap}
""")
    (work / "ReadMoreBytes.lean").write_text(f"def ReadMoreBytes.stopAfterCR : Int := {reset}\n")
    head_reads.write_session(body.Body(candidate), cap, work / "SessionPaths.lean")


def prove(candidate, work):
    paths = run_path(ROOT / "evidence/check-head-paths.py")
    eof = paths["script"]("check-head-eof")
    head_path.extract(body.INSPECT, candidate, work / "HeadBytes.lean")
    eof_path.extract(candidate, work / "EOFBytes.lean")
    paths["buffered"].write_inputs(work, *paths["tables"](candidate))
    values = request_line.translate(request_line.read(candidate, "RequestSeparators"))
    request_line.check_caller(request_line.read(candidate, "ParseRequestLine"), body.Body(candidate))
    defs = [f"def {name} : UInt8 := {value}"
            for name, value in zip(("first", "second", "extra"), values, strict=True)]
    (work / "RequestLineBytes.lean").write_text("\n".join(["namespace RequestLineBytes", *defs,
                                                         "end RequestLineBytes", ""]))
    for module in ("LocalIL", "Chunks", "Writes", "ChunkStream", "EOFBytes", "HeadBytes", "EOFIL", "HeadEOF"):
        eof.require_proof(work, module)
    passed, log = paths["prove"](work)
    if not passed or "sorry" in log:
        raise ValueError(log)
    for name in ("WindowInput", "Window", "Relation"):
        if name != "WindowInput":
            copy(HERE / (name + ".lean"), work)
        subprocess.run(["lean", "-DwarningAsError=true", "-o", name + ".olean", name + ".lean"],
                       cwd=work, env=dict(os.environ, LEAN_PATH=str(work)), timeout=180, check=True)
    print("Lean checked Window, Relation, SplitLine, HeadPaths, EOFIL and HeadEOF")


def replay(root):
    pins = artifacts(root)
    with (root / "trials.jsonl").open() as log:
        require(json.loads(next(log)) == pins, "capture and checked binaries differ")
    stock, candidate = (root / arm / "jit/Http11.dll" for arm in ("stock", "scratch"))
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        window_inputs(stock, candidate, work)
        prove(candidate, work)
    require(artifacts(root) == pins, "files changed during replay")


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve())
