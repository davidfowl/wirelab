"""Check two final reservations and require both false counters to fail."""
from hashlib import sha256
from pathlib import Path
from shutil import copy
import subprocess
from tempfile import TemporaryDirectory

from ..live_buffer.model.check import JAR, PIN
from ..report import require


def check(fault, witness=None):
    with TemporaryDirectory() as tmp:
        copy(Path(__file__).with_name("Owners.tla"), tmp)
        Path(tmp, "Owners.cfg").write_text(f'''INIT Init
NEXT Next
CONSTANT Fault = "{fault}"
INVARIANT Bounds
''')
        run = subprocess.run(["java", "-Xmx128m", "-XX:ActiveProcessorCount=1",
                              "-XX:TieredStopAtLevel=1", "-cp", str(JAR), "tlc2.TLC",
                              "-workers", "1", "-fp", "0", "-seed", "1", "Owners"],
                             cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=60)
        if witness is None:
            require(run.returncode == 0 and "No error has been found" in run.stdout, run.stdout[-1000:])
        else:
            last = run.stdout.rsplit("State ", 1)[-1]
            require(run.returncode != 0 and "Invariant Bounds is violated" in run.stdout
                    and witness in last, run.stdout[-1000:])
        print(fault, next(line for line in run.stdout.splitlines() if "distinct states found" in line))


if __name__ == "__main__":
    require(sha256(JAR.read_bytes()).hexdigest() == PIN, "use the pinned TLC jar")
    check("ok")
    check("credit", "peak = 1")
    check("last", "upper = 0")
