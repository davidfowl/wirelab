"""Check the first ordinary handoff and require publication and expiry races."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.departures.model import PIN


def check(jar, policy, expected="", *terms):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Lead.tla"), tmp)
        witness = expected if expected.startswith("No") or expected == "Counted" else ""
        Path(tmp, "Lead.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Policy = "{policy}"
INVARIANTS Protected {witness}
PROPERTY Complete
''')
        result = subprocess.run(
            ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
             "-fp", "0", "-seed", "1", "Lead"], cwd=tmp, timeout=90, text=True,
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
    check(jar, "lead")
    check(jar, "old", "Protected", "now = 5", 'owner = "absent"', "cutoff = 0")
    check(jar, "stale", "Protected", "now = 35", 'owner = "closing"', "cutoff = 0")
    check(jar, "invert", "Protected", "now = 35", 'owner = "closing"')
    check(jar, "lead", "NoExpiry", "now = 100")
    check(jar, "lead", "NoClip", "now = 60")
    check(jar, "lead", "NoDrain", "drain = 135")
    check(jar, "lead", "Counted", "polls = 2")
