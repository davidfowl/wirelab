"""Check capacity and progress, requiring each seeded fault's specific failure."""
import hashlib
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ...room.eight.model.check import JAR, PIN


def check(slots, fault="none", failure=None):
    with TemporaryDirectory() as folder:
        shutil.copy(Path(__file__).with_name("Prefix.tla"), folder)
        Path(folder, "Prefix.cfg").write_text(f"""SPECIFICATION Spec
CONSTANTS Slots = {slots} Fault = "{fault}"
INVARIANTS Owners Ledger Bound Counts
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             "-cp", str(JAR), "tlc2.TLC", "-workers", "1", "-fp", "0",
             "-seed", "1", "-deadlock", "Prefix"],
            cwd=folder, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    output = run.stdout
    expected = ("No error has been found" if not failure else
                "Temporal properties were violated" if fault == "wait" else
                f"Invariant {failure} is violated")
    if expected not in output or bool(run.returncode) != bool(failure):
        raise ValueError(output[-1800:])
    count = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(slots, fault, expected, count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("use the pinned TLC jar")
    check(0)
    check(2)
    for mode, expected in (("early", "Owners"), ("retake", "Owners"), ("refund", "Ledger"),
                           ("overflow", "Bound"), ("count", "Counts"), ("wait", "Progress")):
        check(2, mode, expected)
