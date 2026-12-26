"""Require both probe checks and four specific negative controls."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[6] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(fault, reason=None, *witness):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / "LiveBuffer.tla", work)
        Path(work, "LiveBuffer.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Accounting AllHeld Withheld Recovered
PROPERTY Progress
""")
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "LiveBuffer"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = result.stdout
    last = output.rsplit("State ", 1)[-1]
    marker = reason or "No error has been found"
    if (bool(result.returncode) != bool(reason) or marker not in output
            or not all(term in last for term in witness)):
        raise ValueError(output[-3000:])
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    count = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(fault, marker, actions[-3:] or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("none")
    check("credit", "Invariant AllHeld is violated", "grant = 8", "copied = 0", "gets = 20")
    check("early", "Invariant Withheld is violated", 'probe = "active"', "sent = 1", "read = 0")
    check("barrier", "Deadlock reached", 'probe = "active"', "copied = 8", "sent = 0")
    check("zero", "Invariant Recovered is violated", "read = 8", "summed = 0", "refund = 0")
