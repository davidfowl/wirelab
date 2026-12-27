"""Check stack order and require a distinct TLC counterexample for each control."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.batch.departures.model import PIN


def check(jar, fault, expected=""):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Order.tla"), tmp)
        witness = "NoFullReturn" if expected == "NoFullReturn" else ""
        Path(tmp, "Order.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Conserved Priority FIFO Publication {witness}
PROPERTY Complete
''')
        result = subprocess.run(
            ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
             "-fp", "0", "-seed", "1", "Order"], cwd=tmp, timeout=90, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    if marker not in result.stdout or bool(result.returncode) != bool(expected):
        raise ValueError(result.stdout[-3000:])
    count = next(line for line in reversed(result.stdout.splitlines()) if "distinct states found" in line)
    print(fault, marker, count, flush=True)


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if sha256(jar.read_bytes()).hexdigest() != PIN:
        raise ValueError("use pinned TLC")
    check(jar, "none")
    check(jar, "lifo", "FIFO")
    check(jar, "drop", "Conserved")
    check(jar, "handoff", "Conserved")
    check(jar, "marker", "Publication")
    check(jar, "none", "NoFullReturn")
