"""Verify the two split-line append sites before replaying the head proofs."""
import json
import os
from pathlib import Path
from runpy import run_path
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.deployment.footprint.first_fill.checked.bridge import pc, require
from bench.deployment.footprint.first_fill.checked.prove import ROOT
from verification import body, eof_path, head_path, head_reads, request_line
from . import helper
from .native.run import artifacts

HERE = Path(__file__).parent
SPAN = "System.Span`1[System.Byte]"
STORAGE = "Wire::Byte[] LineStorage(Int32, Int32)"


def check(old, new):
    """Compare instruction ordinals, not offsets. Two stock regions each shrink by six."""
    require((len(old.rows), len(new.rows)) == (176, 164), "reader lengths")
    require(old.data["locals"] == new.data["locals"], "reader locals")
    for method in (old, new):
        require(method.roots == {0} and all(not method.data[k] for k in ("filters", "catches", "finalizers")),
                "reader exception regions")

    # Stock instructions 73..93 allocate and copy the scanned run.
    # The candidate takes the input slice first. LineStorage cannot touch
    # this disjoint lease. The following count and cursor updates are shared.
    new.match(73, f"""ldarg.0 this
        ldfld Wire::Byte[] input
        ldarg.0 this
        ldfld Wire::Int32 pos
        ldloc.s System.Int32 run
        call System.MemoryExtensions::{SPAN} AsSpan[Byte](Byte[], Int32, Int32)
        stloc.s {SPAN} #5
        ldloca.s {SPAN} #5
        ldarg.0 this
        ldloc.0 System.Int32 count
        ldloc.s System.Int32 run
        call {STORAGE}
        ldloc.0 System.Int32 count
        call System.MemoryExtensions::{SPAN} AsSpan[Byte](Byte[], Int32)
        call {SPAN}::Void CopyTo({SPAN})""")
    require(new.slot("System.Int32 run") == 4 and new.slot(f"{SPAN} #5") == 5, "run slots")
    # Stock 134..150 post-increments count. On a valid append the store
    # succeeds, so incrementing immediately after it leaves the same count.
    new.match(128, f"""ldarg.0 this
        ldloc.0 System.Int32 count
        ldc 1
        call {STORAGE}
        ldloc.0 System.Int32 count
        ldloc.3 System.Byte b
        stelem.i1
        ldloc.0 System.Int32 count
        ldc 1
        add
        stloc.0 System.Int32 count""")

    def move(i):
        require(not (73 < i < 94 or 134 < i < 151), "branch into replaced code")
        return i - 6 * (i >= 94) - 6 * (i >= 151)

    for i, a in enumerate(old.rows):
        if 73 <= i < 94 or 134 <= i < 151:
            continue
        b = new.rows[move(i)]
        def opcode(r):
            return r["name"].removesuffix(".s") if r["targets"] else r["name"]
        require(opcode(a) == opcode(b) and all(a[k] == b[k] for k in ("flow", "symbol", "slot")),
                f"changed reader instruction {i}")
        require(b["targets"] == [pc(new, move(old.by_pc[t])) for t in a["targets"]], f"edge {i}")
        if a["symbol"] is None and not a["targets"]:
            require(old.raw[a["start"]:a["end"]] == new.raw[b["start"]:b["end"]], f"operand {i}")


def verify_reader(stock, candidate, reader, work):
    # First require the original full listing for stock. Resolve the
    # candidate afresh rather than installing a new expected listing.
    expected = head_reads.line_reader(stock)
    listing, reset = head_reads.listing(candidate)
    prior = head_reads.LISTING.read_text().splitlines()
    require(listing[:listing.index("ReadMore")] == prior[:prior.index("ReadMore")]
            and reset == expected, "changed reader prefix or reset")
    check(*(body.Body(dll, "read-path", "ReadMore") for dll in (stock, candidate)))
    storage = body.Body(candidate, "read-path", "LineStorage", inspect=reader)
    helper.check(storage)
    limit, large, small = (storage.number(i) for i in (18, 20, 22))
    cap = head_reads.line_limit(candidate)
    (work / "GrowthInput.lean").write_text(
        f"def GrowthInput.cap : Nat := {cap}\n"
        f"def GrowthInput.rent (n : Nat) := if n ≤ {limit} then {small} else {large}\n")
    (work / "ReadMoreBytes.lean").write_text(f"def ReadMoreBytes.stopAfterCR : Int := {reset}\n")
    head_reads.write_session(body.Body(candidate), cap, work / "SessionPaths.lean")


def prove(candidate, work):
    # Every other input comes directly from the measured candidate DLL.
    paths = run_path(ROOT / "evidence/check-head-paths.py")
    eof = paths["script"]("check-head-eof")
    head_path.extract(body.INSPECT, candidate, work / "HeadBytes.lean")
    eof_path.extract(candidate, work / "EOFBytes.lean")
    paths["buffered"].write_inputs(work, *paths["tables"](candidate))
    values = request_line.translate(request_line.read(candidate, "RequestSeparators"))
    request_line.check_caller(request_line.read(candidate, "ParseRequestLine"), body.Body(candidate))
    defs = [f"def {name} : UInt8 := {value}"
            for name, value in zip(("first", "second", "extra"), values, strict=True)]
    (work / "RequestLineBytes.lean").write_text("\n".join(
        ["namespace RequestLineBytes", *defs, "end RequestLineBytes", ""]))
    for module in ("LocalIL", "Chunks", "Writes", "ChunkStream", "EOFBytes", "HeadBytes", "EOFIL", "HeadEOF"):
        eof.require_proof(work, module)
    passed, log = paths["prove"](work)
    if not passed or "sorry" in log:
        raise ValueError(log)
    for name in ("GrowthInput", "Growth", "Append"):
        file = name + ".lean"
        if name != "GrowthInput":
            (work / file).write_bytes((HERE / file).read_bytes())
        result = subprocess.run(["lean", "-DwarningAsError=true", "-o", name + ".olean", file],
                                cwd=work, env=dict(os.environ, LEAN_PATH=str(work)), timeout=180,
                                capture_output=True, text=True)
        if result.returncode or "sorry" in result.stdout:
            raise ValueError(result.stdout + result.stderr)
    print("Lean checked both append paths, SplitLine, HeadPaths, EOFIL and HeadEOF")


def replay(root):
    pins = artifacts(root)
    with (root / "trials.jsonl").open() as log:
        require(json.loads(next(log)) == pins, "capture and proof inputs differ")
    stock, candidate = (root / arm / "jit/Http11.dll" for arm in ("stock", "scratch"))
    with TemporaryDirectory() as tmp, TemporaryDirectory() as folder:
        work = Path(folder)
        verify_reader(stock, candidate, helper.inspector(Path(tmp)), work)
        prove(candidate, work)
    require(artifacts(root) == pins, "inputs changed during proof")


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve())
