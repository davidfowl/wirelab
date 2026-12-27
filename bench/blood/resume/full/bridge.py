"""Compare the generated receive condition with Lean in a release Blood test."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import PROBE, lazy, prepare

HERE = Path(__file__).parent


def check():
    lazy.check_source()
    answers = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Probe.lean"],
                                      text=True, timeout=90).splitlines()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root/"tree"
        tree.mkdir()
        prepare(tree, "probe", False)
        wire = tree/"src/blood"
        idle = (wire/"idle.blood").read_text()
        if idle.count(PROBE) != 1 or len(answers) != 18:
            raise ValueError("caller or sample changed")
        condition = PROBE.splitlines()[0].split("if ")[1].removesuffix(" {").replace("rx.len()", "used")
        unit = root/"unit"
        unit.mkdir()
        (unit/"package.blood").write_bytes((wire/"package.blood").read_bytes())
        code = ["namespace wire"]
        for name, body in (("offer", condition), ("late", condition.replace(">=", ">")),
                           ("early", condition.replace("spare == 0", "spare <= 1"))):
            code.append(f"priv fn {name}(spare: u64, used: u64) -> bool {{ {body} }}")
        code.append('test "one byte only with no room" {')
        for line in answers:
            spare, used, expected = line.split()
            args = f"({spare}, {used})"
            late = "false" if used == "4096" else expected
            early = "true" if spare == "1" and int(used) >= 4096 else expected
            for name, result in (("offer", expected), ("late", late), ("early", early)):
                code.append(f"    assert {name}{args} == {result}")
        (unit/"test.blood").write_text("\n".join([*code, "}", ""]))
        subprocess.run(["blood", "--db", root/"db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
    print("18 decisions. Late probe differs once, early probe three times.")


if __name__ == "__main__":
    check()
