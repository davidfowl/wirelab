"""Check the scheduling decision, require distinct faults and reach the bypass."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.departures.model import PIN


def check(jar, fault="none", expected="", *terms):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Refill.tla"), tmp)
        witness = "NoInline" if expected == "NoInline" else ""
        Path(tmp, "Refill.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Allowed Restored NoGrant Deadline PollRule {witness}
PROPERTY Complete
''')
        result = subprocess.run(
            ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
             "-fp", "0", "-seed", "1", "Refill"], cwd=tmp, timeout=90, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    last = result.stdout.rsplit("State ", 1)[-1].splitlines()
    if (marker not in result.stdout or bool(result.returncode) != bool(expected)
            or not all("/\\ " + term in last for term in terms)):
        raise ValueError(result.stdout[-2400:])
    count = next(line for line in reversed(result.stdout.splitlines()) if "distinct states found" in line)
    print(fault, marker, terms or count, flush=True)


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if sha256(jar.read_bytes()).hexdigest() != PIN:
        raise ValueError("use pinned TLC")
    check(jar)
    check(jar, "retry", "Allowed", 'before = "retry"')
    check(jar, "lost", "Restored", 'slot = "lost"')
    check(jar, "early", "NoGrant", "grant = TRUE")
    check(jar, "next", "Deadline", "table = 6", "wake = 12")
    check(jar, "now", "Deadline", "clock = 1")
    check(jar, "skip", "PollRule", 'after = "events"')
    check(jar, "none", "NoInline", 'slot = "new"', "grant = TRUE")
