"""Compare the compiled insertion loop with the proved pop order."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import amend, CANDIDATE, configure, prepare

HERE = Path(__file__).parent


def harness(snippet, rows):
    wrong = snippet.replace("let depth = state.due.len()", "let depth = state.held_returns")
    if wrong == snippet:
        raise ValueError("loop shape")
    code = """namespace wire
priv struct Watch {
    due: Vec<u64>,
    held_returns: u64 = 0,
}
priv fn collect(mut state: Watch, move guest: u64) {
""" + snippet + """
}
priv fn short(mut state: Watch, move guest: u64) {
""" + wrong + """
}
"""
    checked = missed = 0
    for leader, batch in ((5, rows[:7]), (0, rows[7:])):
        code += f'test "ordinary leader {leader}" {{\n'
        for var in ("good", "bad"):
            code += f"    let {var} = Watch {{ due: Vec.new_linear<u64>() }}\n"
            code += f"    {var}.due.push_linear({leader})\n"
        old = [leader]
        for k, line in enumerate(batch):
            stack = list(map(int, line.split()))
            if len(stack) != k+2 or stack[-1] != leader:
                raise ValueError("reference depth")
            incoming = stack[0]
            code += f"    collect(mut good, {incoming})\n    short(mut bad, {incoming})\n"
            code += f"    assert good.due.len() == {k+2} && good.held_returns == {k+1}\n"
            # The negative loop shifts k positions then appends its
            # carry, leaving the previous top immediately below it.
            carry = incoming
            for i in range(k):
                old[i], carry = carry, old[i]
            old.append(carry)
            for j, (value, other) in enumerate(zip(stack, old, strict=True)):
                code += f"    assert good.due[{j}] == {value} && bad.due[{j}] == {other}\n"
                checked += 1
                missed += value != other
        code += "}\n"
    if checked != 70 or not missed:
        raise ValueError("coverage")
    return code, missed


def main():
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Batch.lean"],
                                   text=True, timeout=90).splitlines()
    if len(rows) != 14:
        raise ValueError("reference schedule")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = prepare(root)
        configure(src, "fence")
        wire = src/"src/blood"
        room, shutdown = amend((wire/"room.blood").read_text(), (wire/"shutdown.blood").read_text(), CANDIDATE)
        digests = [sha256(x.encode()).hexdigest() for x in (room, shutdown)]
        if digests != ["2ef6a0624144d91ec2f5c85ab3a5ad69c1cacfcf63c2be4af2a2cafe217afa5f",
                       "89ec2759c4b71e91d51593186695200540ca2776ad7080f356f53934e7ae7d96"]:
            raise ValueError("listener source differs from captured build")
        print("candidate", *digests)
        begin = room.index("let depth = state.due.len()", room.index("priv fn welcome("))
        end = room.index("state.due.push_linear(move guest)", begin)
        code, missed = harness(room[begin:room.index("\n", end)], rows)
        unit = root/"unit"
        unit.mkdir()
        (unit/"package.blood").write_bytes((wire/"package.blood").read_bytes())
        (unit/"test.blood").write_text(code)
        subprocess.run(["blood", "--db", root/"db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
    print("70 positions matched, short loop differed at", missed)


if __name__ == "__main__":
    main()
