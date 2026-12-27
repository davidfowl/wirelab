"""Check the watcher delay and require the old, unclipped and cutoff traces."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.departures.model import PIN


def check(jar, policy, expected="", *terms):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Revisit.tla"), tmp)
        witness = expected if expected.startswith("No") else ""
        Path(tmp, "Revisit.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Policy = "{policy}"
INVARIANTS Protected Bound {witness}
PROPERTY Complete
''')
        result = subprocess.run(
            ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
             "-fp", "0", "-seed", "1", "Revisit"], cwd=tmp, timeout=90, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    last = result.stdout.rsplit("State ", 1)[-1].splitlines()
    if (marker not in result.stdout or bool(result.returncode) != bool(expected)
            or not all("/\\ " + term in last for term in terms)):
        raise ValueError(result.stdout[-2400:])
    count = next(line for line in reversed(result.stdout.splitlines()) if "distinct states found" in line)
    print(policy, marker, terms or count, flush=True)


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if sha256(jar.read_bytes()).hexdigest() != PIN:
        raise ValueError("use pinned TLC")
    check(jar, "fence")
    check(jar, "fifo", "Protected", "now = 10", 'seat = "absent"')
    check(jar, "unclipped", "Bound", "cutoff = 20", 'phase = "sleep"')
    check(jar, "fence", "NoEscape", "now = 20", 'seat = "absent"')
    check(jar, "fence", "NoRevisit", "now = 40", 'seat = "ordinary"')
