"""Compatibility fault injection on the ordinary listener's worker start gate."""
from pathlib import Path
import subprocess
import tempfile

PHASE = Path(__file__).resolve().parents[1] / "src/rattle/src/phase.rs"
TEST = "phase::worker_startup_is_atomic"


def check(work, source, expected):
    (work / "phase.rs").write_text(source)
    (work / "main.rs").write_text("mod phase;\n")
    subprocess.run(["rustc", "--edition=2024", "-A", "dead_code", "--test", "main.rs",
                    "-o", "startup"], cwd=work, check=True)
    run = subprocess.run(["./startup", "--exact", TEST], cwd=work, timeout=10,
                         text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if run.returncode != expected or f"test {TEST} ... " not in run.stdout:
        raise RuntimeError(run.stdout)
    if expected and ("left: 1" not in run.stdout or "right: 0" not in run.stdout):
        raise RuntimeError(run.stdout)


with tempfile.TemporaryDirectory() as folder:
    original = PHASE.read_text()
    gate = "let ready = std::sync::Mutex::new(false);"
    if original.count(gate) != 1:
        raise RuntimeError("expected a single startup gate")
    check(Path(folder), original, 0)
    check(Path(folder), original.replace(gate, gate.replace("false", "true")), 101)
    print("Rattle compatibility startup passed. Premature readiness admitted one worker.")
