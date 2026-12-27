"""Check the installed refill window against Lean on both sides of both boundaries."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import amend, configure, prepare

HERE = Path(__file__).parent


def main():
    cases = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Window.lean"],
                                    text=True, timeout=90).splitlines()
    if len(cases) != 27:
        raise ValueError("clock cases")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = prepare(root)
        configure(src, "fence_inline")
        wire = src/"src/blood"
        text = amend((wire/"room.blood").read_text(), False)
        print("inline room", sha256(text.encode()).hexdigest())
        start = text.index("priv fn refill_live(")
        helper = text[start:text.index("\n}", start)+2]
        branch = text[start:text.index("    if full && now >= state.crowd {", start)]
        steps = ["refill_live(now, state.rearm, state.group_until)",
                 "accept_some(listener, options, mut state, 1)",
                 "next = listener.room.table.with { table => table.next }",
                 "now = std.sys.Clock.now()"]
        for step in steps:
            branch = branch[branch.index(step) + len(step):]
        lines = ["namespace wire", helper,
                 helper.replace("refill_live", "early").replace("retry <= now", "retry <= retry"),
                 helper.replace("refill_live", "late").replace("now < stop", "now <= stop"),
                 'test "retry inclusive and group deadline exclusive" {']
        too_soon = too_late = 0
        for row in cases:
            n, r, c, result = row.split()
            now, retry, cutoff = int(n), int(r), int(c)
            early = str(now < cutoff).lower()
            late = str(retry <= now <= cutoff).lower()
            too_soon += result != early
            too_late += result != late
            for name, value in (("refill_live", result), ("early", early), ("late", late)):
                lines.append(f"    assert {name}({n}, {r}, {c}) == {value}")
        if (too_soon, too_late) != (3, 6):
            raise ValueError("insensitive control")
        unit = root/"unit"
        unit.mkdir()
        (unit/"package.blood").write_bytes((wire/"package.blood").read_bytes())
        (unit/"test.blood").write_text("\n".join([*lines, "}", ""]))
        subprocess.run(["blood", "--db", root/"db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
    print(len(cases), "clock decisions matched, controls differed at", too_soon, too_late)


if __name__ == "__main__":
    main()
