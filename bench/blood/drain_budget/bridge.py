"""Compile the exact insertion loop over identities and compare every prefix to Lean."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import acknowledged, fifo, group, prepare

HERE = Path(__file__).parent
ROOM = "ba2af68b6cede3ce450ee1b7ab6acc84835f1ec852256670d989b1c11ef42a42"


def main():
    rows = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Order.lean"],
        text=True, timeout=90).splitlines()
    if len(rows) != 7:
        raise ValueError("prefix schedule")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        wire = prepare(root) / "src/blood"
        room = fifo(acknowledged(group((wire / "room.blood").read_text())))
        if sha256(room.encode()).hexdigest() != ROOM:
            raise ValueError("review changed insertion or caller")
        begin = room.index("for k in 0..state.held_returns")
        end = room.index("state.due.push_linear(move guest)", begin)
        snippet = room[begin:room.index("\n", end)]
        harness = """namespace wire
priv struct Watch {
    due: Vec<u64>,
    held_returns: u64 = 0,
}
priv fn add(mut state: Watch, move guest: u64) {
""" + snippet + """
}
priv fn old(mut state: Watch, move guest: u64) {
    state.held_returns += 1
    state.due.push_linear(move guest)
}
test "held reports retain their relative positions" {
    let state = Watch { due: Vec.new_linear<u64>() }
    let control = Watch { due: Vec.new_linear<u64>() }
"""
        slots = [5, 3, 7, 2, 6, 1, 4]
        checks = misses = 0
        for i, (slot, line) in enumerate(zip(slots, rows, strict=True)):
            harness += f"    add(mut state, {slot})\n    old(mut control, {slot})\n"
            harness += f"    assert state.due.len() == {i+1}\n    assert state.held_returns == {i+1}\n"
            for j, (value, old) in enumerate(zip(map(int, line.split()), slots[:i+1], strict=True)):
                harness += f"    assert state.due[{j}] == {value}\n    assert control.due[{j}] == {old}\n"
                checks += 1
                misses += value != old
        harness += "}\n"
        unit = root / "unit"
        unit.mkdir()
        (unit / "package.blood").write_bytes((wire / "package.blood").read_bytes())
        (unit / "test.blood").write_text(harness)
        subprocess.run(["blood", "--db", root / "db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
        print(checks, "positions matched,", misses, "old append mismatches")


if __name__ == "__main__":
    main()
