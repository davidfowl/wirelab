"""Check the first scripted drain and eventual accept attempts separately."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(mode, claim="", failure="", *witness):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Launch.tla"), work)
        Path(work, "Launch.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT Mode = "{mode}"
INVARIANTS Disjoint {claim}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Launch"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    marker = failure or "No error has been found"
    last = output.rsplit("State ", 2)[-2] if "Stuttering" in output else output.rsplit("State ", 1)[-1]
    if (bool(run.returncode) != bool(failure) or marker not in output
            or not all(term in last for term in witness)):
        raise ValueError(output[-3000:])
    count = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(mode, marker, witness or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("stored", "Capacity")
    check("captured", "Capacity")
    check("detached")
    check("detached", "NoLate", "Invariant NoLate is violated",
          "atDrain = {0}", "attempted = {0, 1, 2, 3}")
    check("detached", "NoEarly", "Invariant NoEarly is violated", "atDrain = {0, 1, 2, 3}")
    check("lost", "", "Temporal properties were violated", "returned = TRUE",
          "ready = {}", "pending = {}")
