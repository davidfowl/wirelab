"""Replay the existing Lean proofs with only the three bridge inputs supplied."""
from pathlib import Path
from runpy import run_path

from verification import head_reads, request_line

ROOT = Path(__file__).resolve().parents[5]


def prove(dll: Path, work: Path):
    if not __debug__:
        raise RuntimeError("enable assertions")
    if {p.name for p in work.iterdir()} != {"HeadBytes.lean", "EOFBytes.lean", "SessionPaths.lean"}:
        raise ValueError("expected only the three bridge inputs in a fresh directory")
    dll, work = dll.resolve(), work.resolve()
    paths = run_path(ROOT / "evidence/check-head-paths.py")
    eof = paths["script"]("check-head-eof")

    # head_reads.extract would replace the bridge's SessionPaths. Keep the
    # original line-reader listing check and extract its one variable operand.
    reset = head_reads.line_reader(dll)
    (work / "ReadMoreBytes.lean").write_text(f"def ReadMoreBytes.stopAfterCR : Int := {reset}\n")
    paths["buffered"].write_inputs(work, *paths["tables"](dll))
    values = request_line.translate(request_line.read(dll, "RequestSeparators"))
    request_line.check_caller(request_line.read(dll, "ParseRequestLine"), head_reads.Body(dll))
    definitions = [f"def {name} : UInt8 := {value}"
                   for name, value in zip(("first", "second", "extra"), values, strict=True)]
    (work / "RequestLineBytes.lean").write_text("\n".join(
        ["namespace RequestLineBytes", *definitions, "end RequestLineBytes", ""]))

    for module in ("LocalIL", "Chunks", "Writes", "ChunkStream", "EOFBytes", "HeadBytes", "EOFIL", "HeadEOF"):
        eof.require_proof(work, module)
    passed, log = paths["prove"](work)
    if not passed or "sorry" in log:
        raise ValueError(log)
    print("Lean checked EOFIL, HeadEOF and HeadPaths")
