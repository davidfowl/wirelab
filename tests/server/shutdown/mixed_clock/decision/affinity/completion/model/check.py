"""Check disposal safety and both orders of disposal and publication."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from .....model.check import JAR, PIN


def check(claim="", skip=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Completion.tla"), work)
        Path(work, "Completion.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT SkipDrain = {str(skip).upper()}
INVARIANTS Lease Ordered {claim}
PROPERTY Progress
''')
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "Completion"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if not (claim or skip):
        if run.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
        return
    violation = "Lease" if skip else claim
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    if not run.returncode or f"Invariant {violation} is violated" not in output:
        raise RuntimeError(output[-3000:])

    def order(*steps):
        if [a for a in actions if a in steps] != list(steps):
            raise RuntimeError(f"{violation} expected {steps}, got {actions}")

    if skip:
        order("Check", "Cancel", "Inspect", "Dispose")
        if "Clear" in actions:
            raise RuntimeError(actions)
    else:
        order("Check", "Reset", "Lock", "Clear", "Signal", "Unlock", "Publish", "Report")
        order("Check", "Cancel", "Inspect", "Lock")
        before, after = {"NoLocked": ("Signal", "Unlock"),
                         "NoPending": ("Unlock", "Publish"),
                         "NoPublished": ("Publish", "Report")}[claim]
        order(before, "Dispose", after)
    print(violation, "rejected", " -> ".join(actions))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    check(skip=True)
    for name in ("NoLocked", "NoPending", "NoPublished"):
        check(name)
