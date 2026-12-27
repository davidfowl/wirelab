"""Check one demand race. Require witnesses in both orders."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.departures.model import PIN


def check(jar, fault="none", expected="", *terms):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Seat.tla"), tmp)
        Path(tmp, "Seat.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANT {expected or "One"}
''')
        cmd = ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
               f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
               "-fp", "0", "-seed", "1", "Seat"]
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
    check(jar)
    check(jar, "none", "NoWorkerWin", 'watch = "veto"', "accepted = TRUE")
    check(jar, "none", "NoWatchWin", 'worker = "late"', "accepted = TRUE")
    check(jar, "none", "NoExpiredVeto", 'worker = "expired"', "departures = 0")
    check(jar, "old", "One", 'worker = "close"', 'watch = "retired"')
    check(jar, "guard", "One", "accepted = FALSE", "moved = 1")
    check(jar, "generation", "One", "accepted = TRUE", "seen = 0", "departures = 1")
    check(jar, "early", "One", "accepted = TRUE", "seen = 1", "departures = 1")
    check(jar, "stamp", "One", 'worker = "expired"', 'watch = "retired"',
          "accepted = FALSE", "moved = 1", "prior = 0", "observed = 0")
