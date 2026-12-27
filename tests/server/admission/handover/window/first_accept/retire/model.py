"""Exercise a slot handover against writes racing the watcher's last poll."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..model import PIN, require


def check(rule, fault="none", claim="", expected=""):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Delayed.tla"), tmp)
        Path(tmp, "Delayed.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Rule = "{rule}"
CONSTANT Fault = "{fault}"
INVARIANT Safe
INVARIANT Bound
PROPERTY Progress
''' + (f"INVARIANT {claim}\n" if claim else ""))
        args = ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                f"-Djava.io.tmpdir={tmp}", "-cp", str(JAR), "tlc2.TLC", "-workers", "1",
                "-fp", "0", "-seed", "1", "Delayed"]
        run = subprocess.run(args, cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    require(marker in run.stdout and bool(run.returncode) == bool(expected), run.stdout[-1400:])
    print(rule, fault, marker, next(l for l in reversed(run.stdout.splitlines()) if "distinct states" in l))


if __name__ == "__main__":
    JAR = Path(os.environ["TLC_JAR"]).resolve()
    require(sha256(JAR.read_bytes()).hexdigest() == PIN, "use pinned TLC")
    check("move", claim="Return")
    check("floor")
    check("floor", claim="Return", expected="Return")
    check("move", claim="Late", expected="Late")
    check("move", fault="skip", expected="Safe")
