"""Check both tail orders and require specific changes to trip the checks."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(last, fault="none", violation="", *witness):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Overlap.tla"), work)
        Path(work, "Overlap.cfg").write_text(f"""SPECIFICATION Spec
CONSTANTS Last = "{last}" Fault = "{fault}"
INVARIANTS Room {violation or "Readings Owner Cleanup"}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Overlap"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if violation:
        state = output.rsplit("State ", 1)[-1]
        if (not run.returncode or f"Invariant {violation} is violated" not in output
                or not all(term in state for term in witness)):
            raise ValueError(output[-3000:])
        result = ", ".join(witness)
    elif run.returncode or "No error has been found" not in output:
        raise ValueError(output[-3000:])
    else:
        result = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(last, fault, result, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("full")
    check("tiny")
    check("full", "early", "Owner", 'finals = <<"tiny", "full">>', "calls = 1")
    check("full", "skip", "Readings", "reads = <<1, 7, 6, 6>>")
    check("tiny", "charge", "Cleanup", 'finals = <<"tiny">>', "calls = 1")
