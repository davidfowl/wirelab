"""Export every instruction before folding, including handler entries."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from verification.head_reads import regions
from .bridge import local, pc, require


def graph(method, start, end):
    raises = regions(method)
    fresh = {0, pc(method, start), pc(method, end)}
    rows = []
    for i, row in enumerate(method.rows):
        address = row["start"]
        normal = list(row["targets"])
        if row["flow"] in ("Next", "Call", "Cond_Branch", "Meta"):
            normal.append(row["end"])
        fault = raises(address)
        inside = start <= i < end
        for target in normal + fault:
            if inside != (start <= method.by_pc[target] < end):
                fresh.add(target)
        op = "other"
        if local(method, row) == 47:
            require(not row["name"].startswith("ldloca"), "selector address escapes")
            op = "write" if row["name"].startswith("stloc") else "read"
        rows.append((address, op, normal, fault))
    return rows, sorted(fresh)


def certificate(rows):
    need = set()
    before = -1
    while before != len(need):
        before = len(need)
        for address, op, normal, fault in reversed(rows):
            if op == "read" or not need.isdisjoint(fault) or (op != "write" and not need.isdisjoint(normal)):
                need.add(address)
    return sorted(need)


def replay(inline, start, end):
    rows, fresh = graph(inline, start, end)
    need = certificate(rows)
    text = Path(__file__).with_name("Slot.lean").read_text()
    # Coalesce runs of consecutive marked instructions. The checker
    # evaluates this predicate at every edge endpoint and every entry.
    spans = []
    for p, op, normal, fault in rows:
        if p in need:
            if not spans or spans[-1][1] != inline.by_pc[p]:
                spans.append([p, inline.by_pc[p] + 1])
            else:
                spans[-1][1] += 1
    predicate = " || ".join(f"({lo} ≤ p && p < {pc(inline, hi)})" for lo, hi in spans)
    data = [f"⟨{p}, .{op}, {n}, {f}⟩" for p, op, n, f in rows]
    parts = ["[" + ",\n".join(data[i:i+32]) + "]" for i in range(0, len(data), 32)]
    table = " ++\n".join(parts)
    text += f"""
namespace Candidate
open Slot
set_option maxRecDepth 8192
set_option maxHeartbeats 8000000
def rows : List Row := {table}
def fresh : List Nat := {fresh}
def need (p : Nat) : Bool := {predicate}
theorem accepted : checked rows fresh need = true := by decide +kernel
theorem assigned (r : Row) (m : r ∈ rows) (h : Unwritten rows fresh r.pc) :
    r.op ≠ .read := noStaleRead accepted m h
#print axioms assigned
end Candidate
"""
    with TemporaryDirectory() as directory:
        source = Path(directory) / "Candidate.lean"
        source.write_text(text)
        return subprocess.run(["lean", "-DwarningAsError=true", source], timeout=120,
                              text=True, capture_output=True)


def verify(inline, start, end):
    result = replay(inline, start, end)
    if result.returncode or "sorry" in result.stdout:
        raise ValueError(result.stdout + result.stderr)
    print(result.stdout.strip())
    print(f"slot 47 checked across {len(inline.rows)} instructions")
