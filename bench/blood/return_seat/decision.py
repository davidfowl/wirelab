"""Exercise the exact final worker predicate and detect both omitted checks."""
from itertools import product
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..eligibility.capture import require
from .build import HELPER, PIN, ROOT, change

HERE = Path(__file__).parent


def main():
    maximum = (1 << 64)-1
    samples = [(n, n+d, f) for n, d, f in product(
        [0, 1, 8, 512, maximum-2, maximum-1, maximum], [0, 1, 2], [0, 1]) if n+d <= maximum]
    verdicts = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE/"Seat.lean",
         *[f"{n},{m},{f}" for n, m, f in samples]], text=True, timeout=120).splitlines()
    unchecked = change(change(HELPER, "allow_claim", "ignores_count"), "full && observed == departures", "full")
    occupancy = change(change(HELPER, "allow_claim", "ignores_full"), "full && ", "")
    lines = ["namespace wire", HELPER, unchecked, occupancy, 'test "final claim" {']
    count = vacancy = 0
    for (n, m, full), result in zip(samples, verdicts, strict=True):
        require(result in ("0", "1"), "bad decision")
        for name, answer in (("allow_claim", int(result)), ("ignores_count", full), ("ignores_full", n == m)):
            lines.append(f"    assert {name}({n}, {m}, {str(bool(full)).lower()}) == {str(bool(answer)).lower()}")
            if answer != int(result):
                count += name == "ignores_count"
                vacancy += name == "ignores_full"
    require(count and vacancy, "untested guard")
    with TemporaryDirectory() as tmp:
        source = subprocess.check_output(["git", "show", f"{PIN}:src/blood/package.blood"], cwd=ROOT)
        Path(tmp, "package.blood").write_bytes(source)
        Path(tmp, "check.blood").write_text("\n".join([*lines, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=tmp, check=True)
    print(len(samples), "cases, ignoring departure count differs on", count, "ignoring full differs on", vacancy)


if __name__ == "__main__":
    main()
