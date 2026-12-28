"""Require each deliberately stronger assumption to expose its own witness."""
from hashlib import sha256
import os
from pathlib import Path
from shutil import copy
import subprocess
from tempfile import TemporaryDirectory

from ..return_seat.model import PIN
from .gates import require


def check(mode, *terms, model="Edge"):
    jar = Path(os.environ.get("TLC_JAR", "../scratch/tla2tools.jar")).resolve()
    require(sha256(jar.read_bytes()).hexdigest() == PIN, "wrong TLC")
    with TemporaryDirectory() as tmp:
        copy(Path(__file__).with_name(model + ".tla"), tmp)
        Path(tmp, model + ".cfg").write_text(f'INIT Init\nNEXT Next\nCONSTANT Mode = "{mode}"\nINVARIANT Goal\n')
        r = subprocess.run(["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                            f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                            "-fp", "0", "-seed", "1", model], cwd=tmp, capture_output=True, text=True)
    if terms:
        final = r.stdout.rsplit("State ", 1)[-1]
        require(r.returncode != 0 and "Invariant Goal is violated" in r.stdout
                and all(term in final for term in terms), r.stdout[-800:])
    else:
        require(r.returncode == 0 and "No error has been found" in r.stdout, r.stdout[-800:])
    print(mode, next(line for line in r.stdout.splitlines() if "distinct states found" in line))


if __name__ == "__main__":
    check("aligned")
    check("coarse", "due = 0", "scan = 1050")
    check("blind", "ready = TRUE", "lost = TRUE")
    check("inherited", "scan = 925", "lost = TRUE")
    check("renew", model="Notice")
    check("ignoreMove", "moved = 1", "committed = TRUE", model="Notice")
    check("ignoreLeft", "left = 1", "committed = TRUE", model="Notice")
    check("noFinal", "seenMove = 0", "moved = 1", model="Notice")
    check("sameOwner", "owner = 1", "committed = TRUE", model="Notice")
    check("identity", model="Notice")
    check("scanOnly", "owner = 1", "committed = TRUE", model="Notice")
    check("global", model="Partition")
    check("local", "chosen = 2", model="Partition")
