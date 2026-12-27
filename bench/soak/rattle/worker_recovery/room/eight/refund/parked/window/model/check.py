"""Compare direct reads and require counterexamples to stronger claims."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(claim="", *witness, fault="none"):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Window.tla"), work)
        Path(work, "Window.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS {claim or "Exclusive Transferred Ordered Skipped Attempted"}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Window"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    marker = f"Invariant {claim} is violated" if claim else "No error has been found"
    last = output.rsplit("State ", 1)[-1]
    if (bool(run.returncode) != bool(claim) or marker not in output
            or not all(term in last for term in witness)):
        raise ValueError(output[-3000:])
    count = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(fault, marker, witness or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    check("EagerSkipped", 'event = "skip"', "eager = 24576", "deferred = 8192")
    check("NoBytesNoGrowth", 'event = "timeout"', "length = 8192", "deferred = 24576")
    check("SameOwner", 'event = "resume"', "owners = {2}")
    check("Exclusive", "owners = 1..2", fault="copy")
    check("Transferred", 'event = "resume"', "deferred = 8192", fault="shrink")
