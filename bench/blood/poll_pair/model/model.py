"""Exercise both welcome capacities and require bypass, expiry and swap witnesses."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.departures.model import PIN


def check(jar, policy, expected="", *terms, most=0):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Pair.tla"), tmp)
        witness = expected if expected.startswith("No") else ""
        Path(tmp, "Pair.cfg").write_text(f'''SPECIFICATION Spec
CONSTANTS Policy = "{policy}" Limit = {most}
INVARIANTS Conserved FIFO Protected {witness}
PROPERTY Complete
''')
        result = subprocess.run(
            ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
             "-fp", "0", "-seed", "1", "Pair"], cwd=tmp, timeout=90, text=True,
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
    check(jar, "pair")
    check(jar, "old", "Protected", "shared = <<2>>", most=1)
    check(jar, "old", "Protected", "popped = <<2>>", most=9)
    check(jar, "short", "FIFO", "due = <<7, 2>>")
    check(jar, "bypass", "Protected", 'leader = "away"', "time = 0", most=1)
    check(jar, "pair", "NoMix", "popped = <<2>>")
    check(jar, "pair", "NoExpiry", 'leader = "away"')
    check(jar, "pair", "NoFull", "held = 7")
