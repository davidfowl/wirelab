"""Compare the exact §661 watcher amendment with Lean for both sides of the cutoff."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import configure, prepare

HERE = Path(__file__).parent


def main():
    lines = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Revisit.lean"],
                                    timeout=90, text=True).splitlines()
    if len(lines) != 18:
        raise ValueError("clock cases")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = prepare(root)
        configure(src, "fence")
        wire = src / "src/blood"
        room = (wire/"room.blood").read_text()
        for link in ("state.publish_until = state.group_until",
                     "if pending { revisit_pending(now, state.publish_until) } else { drain }",
                     "if state.group_until < until { until = state.group_until }",
                     "now >= state.group_until || (!pending && now >= drain)"):
            if room.count(link) != 1:
                raise ValueError("review caller")
        start = room.index("priv fn revisit_pending(")
        helper = room[start:room.index("\n}", start)+2]
        other = helper.replace("revisit_pending", "unclipped").replace("end - now <= 10000000", "end == now")
        code = ["namespace wire", helper, other, 'test "never request a poll beyond the cutoff" {']
        misses = 0
        for line in lines:
            now, cutoff, target = map(int, line.split())
            wrong = now + 10000000 if cutoff > now else cutoff
            misses += wrong != target
            for name, expected in (("revisit_pending", target), ("unclipped", wrong)):
                code.append(f"    assert {name}({now}, {cutoff}) == {expected}")
        if misses != 6:
            raise ValueError("control")
        unit = root / "unit"
        unit.mkdir()
        (unit / "package.blood").write_bytes((wire / "package.blood").read_bytes())
        (unit / "test.blood").write_text("\n".join([*code, "}", ""]))
        subprocess.run(["blood", "--db", root / "db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
        print(len(lines), "native decisions matched,", misses, "unclipped differences")


if __name__ == "__main__":
    main()
