"""Compile the actual group cutoff from both listener edits against Lean."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .group import acknowledged, group, prepare

HERE = Path(__file__).parent


def main():
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Bound.lean"],
                                   text=True, timeout=90).splitlines()
    if len(rows) != 30:
        raise ValueError("cutoff schedule")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        wire = prepare(root) / "src/blood"
        code = group((wire / "room.blood").read_text())
        helper = "priv fn group_end" + code.split("priv fn group_end", 1)[1].split("\n}", 1)[0] + "\n}"
        for listener in (code, acknowledged(code)):
            if not (listener.count(helper) == 1 and listener.count("group_end(now, guest.until, existing)") == 1
                    and listener.count("join_group(listener, guest, state.group_until)") == 1):
                raise ValueError("check the caller")
        faulty = helper.replace("group_end", "renew").replace("existing == 0", "existing >= 0")
        source = ["namespace wire", helper, faulty, 'test "a second return cannot extend the cutoff" {']
        misses = 0
        for row in rows:
            now, original, existing, target = map(int, row.split())
            renewed = min(original, now + 750000000)
            if renewed <= now:
                renewed = 0
            misses += target != renewed
            args = f"({now}, {original}, {existing})"
            source += [f"    assert group_end{args} == {target}", f"    assert renew{args} == {renewed}"]
        if not misses:
            raise ValueError("insensitive schedule")
        unit = root / "unit"
        unit.mkdir()
        (unit / "package.blood").write_bytes((wire / "package.blood").read_bytes())
        (unit / "test.blood").write_text("\n".join([*source, "}", ""]))
        subprocess.run(["blood", "--db", root / "db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
    print(len(rows), "native decisions,", misses, "renewal mismatches")


if __name__ == "__main__":
    main()
