"""Check overlap, require replacement traces and reject broken guards."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.departures.model import PIN


def check(jar, fault="none", expected="", *terms):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Overlap.tla"), tmp)
        witness = expected if expected.startswith("No") else ""
        Path(tmp, "Overlap.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Sampled Stable {witness}
PROPERTY Progress
''')
        result = subprocess.run(
            ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
             "-fp", "0", "-seed", "1", "Overlap"], cwd=tmp, text=True, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    last = result.stdout.rsplit("State ", 1)[-1].splitlines()
    if (marker not in result.stdout or bool(result.returncode) != bool(expected)
            or not all("/\\ " + term in last for term in terms)):
        raise ValueError(result.stdout[-2600:])
    count = next(line for line in reversed(result.stdout.splitlines()) if "distinct states found" in line)
    print(fault, marker, terms or count, flush=True)


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if sha256(jar.read_bytes()).hexdigest() != PIN:
        raise ValueError("use pinned TLC")
    check(jar)
    check(jar, "none", "NoInheritance", "arrived = 3", "tick = 4", "positives = 4")
    check(jar, "none", "NoRestart", "arrived = 4", "tick = 6", "positives = 3")
    check(jar, "cached", "Sampled", "queue = <<>>", 'phase = "accept"')
    check(jar, "generation", "Sampled", "outside = TRUE", 'phase = "accept"')
    check(jar, "retain", "Sampled", "arrived = 3", "positives = 2")
    check(jar, "poll", "Sampled", "arrived = 4", "positives = 1")
