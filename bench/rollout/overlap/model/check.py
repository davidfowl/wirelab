"""Run the bounded handover checks, including two required failures."""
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


def check(wait, dependent, early=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / "Overlap.tla", work)
        Path(work, "Overlap.cfg").write_text(f"""SPECIFICATION Spec
CONSTANTS WaitForExit = {str(wait).upper()} Dependent = {str(dependent).upper()}
          StopEarly = {str(early).upper()}
INVARIANT Barrier
PROPERTY Progress
""")
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Overlap"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = result.stdout
    last = output.rsplit("State ", 1)[-1]
    if early:
        expected = ("Invariant Barrier is violated" in output and
                    'old = "draining"' in last and 'candidate = "checking"' in last)
    elif wait and dependent:
        expected = ("Deadlock reached" in output and 'old = "draining"' in last
                    and 'candidate = "ready"' in last and 'post = "held"' in last
                    and 'get = "queued"' in last)
    else:
        expected = "No error has been found" in output
    if not expected or bool(result.returncode) != (early or (wait and dependent)):
        raise RuntimeError(output[-3000:])
    trace = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    count = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(f"{wait=} {dependent=} {early=}", " -> ".join(trace) or count)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    for wait in (False, True):
        for dependent in (False, True):
            check(wait, dependent)
    check(False, True, early=True)
