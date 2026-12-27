"""Compile the candidate's offer arithmetic against the independent Lean table."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import prepare


def extract(wire):
    idle = (wire / "idle.blood").read_text()
    block = next(line for line in (wire / "limits.blood").read_text().splitlines()
                 if line.startswith("priv const IO_BLOCK_BYTES:"))
    lines = idle.splitlines()
    start, = [i for i, line in enumerate(lines) if "let room = if spare" in line]
    room, ask, branch, clear, call = (s.strip() for s in lines[start:start + 5])
    if clear != "visit.window.clear()" or call != "let state = arrived_upto(peer, mut visit.window, ask)?":
        raise ValueError("window call changed")
    if not branch.startswith("let next = if ") or not branch.endswith(" {"):
        raise ValueError("eligibility changed")
    body = "\n".join([room, ask, branch.removeprefix("let next = ") + " ask } else { 0 }"])
    return block, body.replace("rx.len()", "used").replace("rx.cap()", "(used + spare)")


def check():
    proof = Path(__file__).with_name("Window.lean")
    sample = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", proof],
                                     text=True, timeout=90)
    table = [tuple(map(int, row.split())) for row in sample.splitlines()]
    if len({(s, u) for s, u, _ in table}) != 27:
        raise ValueError("incomplete table")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree, unit = root / "tree", root / "unit"
        tree.mkdir()
        unit.mkdir()
        prepare(tree, "window", False)
        wire = tree / "src/blood"
        (unit / "package.blood").write_bytes((wire / "package.blood").read_bytes())
        block, body = extract(wire)
        code = ["namespace wire", block]
        for name, expr in (("offer", body), ("short", body.replace("{ ask }", "{ 1 }")),
                           ("late", body.replace(">= 4096", "> 4096"))):
            code.append(f"priv fn {name}(spare: u64, used: u64) -> u64 {{\n{expr}\n}}")
        code.append('test "full window offer" {')
        for spare, used, expected in table:
            args = f"({spare}, {used})"
            code.append(f"    assert offer{args} == {expected}")
            code.append(f"    assert short{args} == {int(expected > 0)}")
            code.append(f"    assert late{args} == {0 if used == 4096 else expected}")
        (unit / "test.blood").write_text("\n".join([*code, "}", ""]))
        subprocess.run(["blood", "--db", root / "db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
    print("Checked 27 offers against Lean and two altered decisions.")


if __name__ == "__main__":
    check()
