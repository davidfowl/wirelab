"""Check the Blood switch clock in emitted code and replay the equality boundary."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance import switch_failure as probe
from verification.blood_handoff import compile_lean, copy_probe
from verification.blood_switch_clock import comparison


def deadline_cases(binary):
    # The clock advances by the number of bytes actually fetched, including
    # an opaque suffix in the same recv. Adjust for the last short read.
    count = 0
    for op, grant in probe.GRANTS.items():
        for interim in (b"", probe.HINT):
            for suffix in (b"", b"abc"):
                head = interim + grant
                for width in (1, 8192):
                    image = head + suffix
                    fetched = len(head) if width == 1 else len(image)
                    for delta in (1, 0, -1):
                        deadline = fetched + delta
                        result = "switched" if delta > 0 else "timeout"
                        case = probe.Case(op, width, None, image, result)
                        row = subprocess.check_output([binary, "--switch-deadline", str(deadline)],
                                                      input=case.row(), text=True, timeout=10)
                        actual = fetched if width != 1 else min(fetched, deadline)
                        # Observe the part fetched by HTTP, never drain the new owner.
                        probe.observe(probe.Case(op, width, None, image[:actual], result), row)
                        count += 1
    print(count, "virtual schedule checks passed around the final refill.")


def emitted(work, app):
    ir = work / "ir"
    subprocess.run(["blood", "build", "--emit", "ir", "-o", ir], cwd=app, check=True, timeout=240)
    modules = {p: p.read_text() for p in ir.glob("*.ll")}
    op = comparison(modules)
    symbol = {"uge": "≥", "ugt": ">"}[op]
    print("Three Blood specializations use", op)
    (work / "ClockInput.lean").write_text(
        f"def expired (now deadline : Nat) : Bool := decide (now {symbol} deadline)\n")
    compile_lean(work, "ClockInput")


def check(work):
    for name in ("PhaseClock", "BloodSwitchClock"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)
    compile_lean(work, "PhaseClock")
    app = ROOT / "tests/library/blood"
    emitted(work, app)
    compile_lean(work, "BloodSwitchClock", "BloodSwitchClock.agrees")
    deadline_cases(app / "checks")
    copy_probe(ROOT, work)
    source = work / "src/blood/client_handoff.blood"
    text = source.read_text()
    guard = "std.sys.Clock.now() >= until"
    if text.count(guard) != 1:
        raise ValueError("missing publication guard")
    source.write_text(text.replace(guard, "std.sys.Clock.now() > until"))
    app = work / "tests/library/blood"
    changed = work / "changed"
    changed.mkdir()
    emitted(changed, app)
    (changed / "Equality.lean").write_text("""import ClockInput
theorem acceptsEquality (n : Nat) : expired n n = false := by simp [expired]
#print axioms acceptsEquality
""")
    compile_lean(changed, "Equality", "acceptsEquality")
    subprocess.run(["blood", "build", "-o", "checks"], cwd=app, check=True, timeout=240)
    print("Equality mutation passed", probe.check([app / "checks", "--switch-failure"]), "ordinary switch schedules.")
    try:
        deadline_cases(app / "checks")
    except ValueError as error:
        if str(error) != "expected ('timeout', 19, 1, 1), got ('switched', 19, 0, 1)":
            raise
        print("Equality mutation caught at CONNECT byte 19.", error)
    else:
        raise RuntimeError("missed deadline equality")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
