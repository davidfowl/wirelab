"""Check the one-GET policy and require concrete counterexamples with TLC."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[4] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(retry, invariants, trace=None):
    config = f"""SPECIFICATION Spec
CONSTANT Retry = {str(retry).upper()}
INVARIANTS {invariants}
"""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Renew.tla", folder)
        Path(folder, "Renew.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Renew"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    expected = f"Invariant {invariants} is violated" if trace else "No error has been found"
    if bool(result.returncode) != bool(trace) or expected not in output:
        raise ValueError(output[-3000:])
    if trace:
        steps = re.findall(r"^State \d+: <(\w+) ", output, re.M)[1:]
        if steps != trace.split():
            raise ValueError(output[-3000:])
        print(" -> ".join(steps))
    count = next(line for line in output.splitlines() if "distinct states found" in line)
    print("retry" if retry else "current", invariants, expected, count, flush=True)


if __name__ == "__main__":
    subprocess.run(["lean", "-DwarningAsError=true", "Renew.lean"], cwd=HERE, check=True, timeout=90)
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check(False, "OneCall OneEffect ReplyHasCause NoHiddenDuplicate")
    check(False, "NoLateLoss", "Quiet Fin Submit EOF")
    check(True, "ReplyHasCause")
    check(True, "OneCall", "Quiet Fin Submit EOF Connect Submit")
    duplicate = "Quiet Submit Process Fin EOF Connect Submit Process"
    check(True, "OneEffect", duplicate)
    check(True, "NoHiddenDuplicate", duplicate + " FirstByte Verify")
