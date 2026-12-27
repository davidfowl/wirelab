"""Check the proposed Blood veto against the addition rule in Lean."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .trial import HELPER, PIN, seat


def compare(mutated=False):
    since = 5000000000
    samples = [(used, since, since+delta) for used in (0, 1, 2, 100)
               for delta in (-1, 0, 399999999, 400000000, 400000001)]
    source = Path(__file__).with_name("Return.lean")
    args = [f"{n},{s},{t}" for n, s, t in samples]
    expected = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", source, *args],
                                       text=True, timeout=90).splitlines()
    helper = HELPER if not mutated else seat.change(HELPER, "< 400000000", "<= 400000000")
    program = ["namespace wire", helper, 'test "return boundary" {']
    for (used, start, now), result in zip(samples, expected, strict=True):
        program.append(f"    assert awaiting_reuse({used}, {start}, {now}) == {result}")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        package = seat.prepare(root, "refill", PIN)/"src/blood/package.blood"
        app = root/"sample"
        app.mkdir()
        (app/"package.blood").write_bytes(package.read_bytes())
        (app/"check.blood").write_text("\n".join([*program, "}", ""]))
        cmd = ["blood", "--db", root/"db", "test", "--engine", "native", "--release"]
        return subprocess.run(cmd, cwd=app, capture_output=True, text=True, timeout=180)


if __name__ == "__main__":
    for mutation in (False, True):
        run = compare(mutation)
        report = run.stdout + run.stderr
        expected = ("assert failed in wire:wire.return boundary", "true != false", "passed=0 failed=1") if mutation else ("passed=1 failed=0",)
        if run.returncode != int(mutation) or not all(marker in report for marker in expected):
            raise ValueError(report)
        print("caught inclusive cutoff" if mutation else "20 native samples agree with Lean")
