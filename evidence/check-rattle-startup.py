"""Compatibility fault injection on two rules in phase.rs: when workers start,
and which buffered bytes a parser may take without a look at the clock."""
from pathlib import Path
import subprocess
import tempfile

PHASE = Path(__file__).resolve().parents[1] / "src/rattle/src/phase.rs"
TEST = "phase::worker_startup_is_atomic"
HAND = "phase::only_bytes_that_came_in_time_are_at_hand"


def check(work, source, expected, test=TEST):
    (work / "phase.rs").write_text(source)
    (work / "main.rs").write_text("mod phase;\n")
    subprocess.run(["rustc", "--edition=2024", "-A", "dead_code", "--test", "main.rs",
                    "-o", "startup"], cwd=work, check=True)
    run = subprocess.run(["./startup", "--exact", test], cwd=work, timeout=10,
                         text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if run.returncode != expected or f"test {test} ... " not in run.stdout:
        raise RuntimeError(run.stdout)
    if expected and test == TEST and ("left: 1" not in run.stdout or "right: 0" not in run.stdout):
        raise RuntimeError(run.stdout)


with tempfile.TemporaryDirectory() as folder:
    original = PHASE.read_text()
    gate = "let ready = std::sync::Mutex::new(false);"
    if original.count(gate) != 1:
        raise RuntimeError("expected a single startup gate")
    check(Path(folder), original, 0)
    check(Path(folder), original.replace(gate, gate.replace("false", "true")), 101)
    print("Rattle compatibility startup passed. Premature readiness admitted one worker.")
    check(Path(folder), original, 0, HAND)
    here = "let here = !self.expired && !self.reader.buffer().is_empty();"
    for name, old, new in (("take the bytes of a late read", here, here.replace("!self.expired && ", "")),
                           ("look at the clock for every line", here, "let here = false;"),
                           ("forget that a request began", "self.saw_byte |= here;", "")):
        if original.count(old) != 1:
            raise RuntimeError(f"expected one place to {name}")
        check(Path(folder), original.replace(old, new), 101, HAND)
        print(f"caught: {name}")
