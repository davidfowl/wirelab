"""Check the split client gate, including early and absent wakeups."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.soak.rattle.retention.fixed import SLOTS
from bench.soak import run
from ..idle_return.model.check import JAR, PIN
from ..report import require


def check(fault, reason=None):
    with TemporaryDirectory() as root:
        shutil.copy(Path(__file__).with_name("Phases.tla"), root)
        Path(root, "Phases.cfg").write_text(f"""SPECIFICATION Spec
CONSTANTS Uploads = {SLOTS} Clients = {run.STEADY} Fault = "{fault}"
INVARIANT Separate
PROPERTY Progress
""")
        # Completion terminates the driver. Allow terminal stuttering
        # so TLC checks liveness even for an omitted wakeup.
        command = ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                   f"-Djava.io.tmpdir={root}", "-cp", str(JAR), "tlc2.TLC", "-deadlock",
                   "-workers", "1", "-fp", "0", "-seed", "1", "Phases"]
        p = subprocess.run(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=60)
    if reason:
        require(p.returncode and reason in p.stdout, p.stdout[-1800:])
        print(fault, reason)
    else:
        require(not p.returncode and "No error has been found" in p.stdout, p.stdout[-1800:])
        print(next(line for line in p.stdout.splitlines() if "distinct states found" in line))


if __name__ == "__main__":
    require(sha256(JAR.read_bytes()).hexdigest() == PIN, "pinned TLC")
    check("none")
    check("early", "Invariant Separate is violated")
    check("lost", "Temporal properties were violated")
