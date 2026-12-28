"""Extract the built policy, compare native ages with Lean at both thresholds."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .check_window import boundary
from .edge import candidate, spacing


def compare():
    base = spacing.BASE
    root = spacing.ROOT
    text = subprocess.check_output(["git", "show", base+":src/blood/room.blood"], cwd=root, text=True)
    room = candidate(text, True)
    idle = subprocess.check_output(["git", "show", base+":src/blood/idle.blood"], cwd=root, text=True)
    constants = [line for line in idle.splitlines()
                 if line.startswith(("priv const CROWD_INTERVAL_NS:", "priv const GRACE_NS:"))]
    rule = boundary.function(room, "next_idle_check")
    ages = sorted({0, 1, *(t + d for t in (825000000, 925000000, 950000000, 975000000)
                          for d in (-1, 0, 1))})
    command = ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Edge.lean")]
    answers = subprocess.check_output([*command, *map(str, ages)], text=True).splitlines()
    lines = [*constants, rule, boundary.function(room, "protected_wait"),
             'test "aligned idle confirmation" {',
             '    assert CROWD_INTERVAL_NS == 100000000',
             '    assert GRACE_NS == 50000000']
    for age, result in zip(ages, answers, strict=True):
        delay, protected = result.split()
        lines += [f"    assert next_idle_check({age}) == {delay}",
                  f"    assert protected_wait(1, 1, {age+1}) == {protected}",
                  f"    assert !protected_wait(1, 0, {age+1})",
                  f"    assert !protected_wait(2, 1, {age+2})"]
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)
        (dest / "package.blood").write_bytes((root/"src/blood/package.blood").read_bytes())
        (dest / "check.blood").write_text("\n".join([*lines, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=dest, check=True)
    print(len(ages), "clock samples")


if __name__ == "__main__":
    compare()
