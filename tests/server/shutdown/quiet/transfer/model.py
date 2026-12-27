"""Check the drain decision and distinguish stale observations from missing owners."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[5] / "scratch/tla2tools.jar")).resolve()


def check(guard, invariant="Drained"):
    config = f'''SPECIFICATION Spec
CONSTANT Guard = "{guard}"
INVARIANT {invariant}
PROPERTY Prompt
'''
    with TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Transfer.tla", tmp)
        Path(tmp, "Transfer.cfg").write_text(config)
        run = subprocess.run(
            ["java", f"-Djava.io.tmpdir={tmp}", "-Xmx192m", "-cp", str(JAR),
             "tlc2.TLC", "-workers", "1", "-fp", "0", "Transfer"],
            cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
    valid = guard == "count"
    expected = "No error has been found" if valid else f"Invariant {invariant} is violated"
    if expected not in run.stdout or (run.returncode == 0) != valid:
        raise ValueError(run.stdout[-2500:])
    counts = next(line for line in reversed(run.stdout.splitlines()) if "distinct states found" in line)
    print(guard, expected, counts)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise ValueError("unexpected TLC jar")
    check("count")
    check("old")
    check("snapshot")
    check("old", "Seated")
    check("snapshot", "Taken")
    check("snapshot", "Returning")
