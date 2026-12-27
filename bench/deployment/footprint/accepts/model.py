"""Check the 16-handler barrier and independent progress and accounting faults."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from tests.server.shutdown.slot_start.front.model.check import JAR, PIN


def test(fault, expected):
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Accepts.tla"), tmp)
        Path(tmp, "Accepts.cfg").write_text(f'''SPECIFICATION Spec
CONSTANTS Width = 4 Slots = 16 Fault = "{fault}"
INVARIANT Safe
PROPERTY Progress
''')
        proc = subprocess.run(["java", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC", "-Xmx256m",
                               "-cp", JAR, "tlc2.TLC", "-workers", "1", "-fp", "0", "-seed", "1", "Accepts"],
                              text=True, capture_output=True, cwd=tmp, timeout=90)
    result = proc.stdout + proc.stderr
    if (proc.returncode == 0) != (fault == "none") or expected not in result:
        raise ValueError(result[-1500:])
    if fault == "late":
        last = result.split("Stuttering")[0].rsplit("<Dispatch ", 1)[-1]
        if not all(part in last for part in ("held = 4", "waiting = 12", "free = 0", "stopping = FALSE")):
            raise ValueError("unexpected late-release counterexample")
    count = re.search(r"(\d+) distinct states found", result)
    print(fault, expected, count[1] if count else "no count")


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("TLC version")
    test("none", "No error has been found")
    test("late", "Temporal properties were violated")
    test("strand", "Deadlock reached")
    test("leak", "Invariant Safe is violated")
