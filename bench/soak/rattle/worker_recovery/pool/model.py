"""Check the full-grant model and the counterexamples that distinguish its rules."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[5] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(fault, violation=None):
    spec = "Base" if fault == "unfair" else "Spec"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(HERE / "Vectors.tla", work)
        (work / "Vectors.cfg").write_text(f"""SPECIFICATION {spec}
CONSTANT Fault = "{fault}"
INVARIANTS Cap Storage Credit
PROPERTY Recovery
""")
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={work}", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Vectors"], cwd=work, timeout=60,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    expected = ("Temporal properties were violated" if violation == "Recovery" else
                f"Invariant {violation} is violated" if violation else "No error has been found")
    if expected not in output or bool(result.returncode) != bool(violation):
        raise ValueError(output[-3000:])
    if fault == "uncapped":
        idle = [int(n) for n in re.findall(r"^/\\ idle = (\d+)$", output, re.M)]
        if idle != [0, 0, 0, 0, 1, 2, 3]:
            raise ValueError(output[-3000:])
    if fault == "unfair" and "Stuttering" not in output:
        raise ValueError(output[-3000:])
    print(fault, expected, next(s for s in output.splitlines() if "distinct states found" in s))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check("none")
    check("uncapped", "Cap")
    check("early", "Credit")
    check("unfair", "Recovery")
