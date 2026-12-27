"""Check the timer and require concrete failures for each broken policy."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.departures.model import PIN


def check(jar, fault="none", expected="", *terms, earliest=False):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Eligible.tla"), tmp)
        Path(tmp, "Eligible.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Timing Fresh Safe Live {"Earliest" if earliest else ""}
PROPERTY Progress
''')
        cmd = ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
               f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
               "-fp", "0", "-seed", "1", "Eligible"]
        result = subprocess.run(cmd, cwd=tmp, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=90)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    last = result.stdout.rsplit("State ", 1)[-1]
    if (marker not in result.stdout or bool(result.returncode) != bool(expected)
            or not all(term in last for term in terms)):
        raise ValueError(result.stdout[-2000:])
    count = terms or next(s for s in reversed(result.stdout.splitlines()) if "distinct states found" in s)
    print(fault, marker, count, flush=True)


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if sha256(jar.read_bytes()).hexdigest() != PIN:
        raise ValueError("use pinned TLC")
    check(jar, earliest=True)
    check(jar, "old")
    check(jar, "old", "Earliest", "due = 1100", earliest=True)
    check(jar, "first", "Timing", "first = 980", "due = 1050")
    check(jar, "always", "Timing", "due = 1050")
    check(jar, "stale", "Fresh", 'change = "move"')
    check(jar, "cached", "Safe", 'change = "empty"')
    check(jar, "skip", "Safe", 'change = "read"')
    check(jar, "grace", "Safe", "turn = ")
