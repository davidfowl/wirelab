"""Bound one attempt and one race, including rejection and both receive paths."""
from hashlib import sha256
import os
from pathlib import Path
from shutil import copy
from subprocess import run, PIPE, STDOUT
from tempfile import TemporaryDirectory

from .....departures.model import PIN

FAULTS = {"none": (), "ungrouped": ("Stuttering",), "stale": ("<Offer ", "stale = TRUE"), "double": ("<Send ", "seated = TRUE"),
          "refund": ("<Reject ", "seated = TRUE")}


def check(jar, fault):
    with TemporaryDirectory() as folder:
        copy(Path(__file__).with_name("Offer.tla"), folder)
        if fault == "ungrouped":
            # Retain the initial model's accidental guard on the offer action.
            model = Path(folder, "Offer.tla")
            model.write_text(model.read_text().replace(r"stale' = (win /\ balance # seen)",
                                                        r"stale' = win /\ balance # seen"))
        Path(folder, "Offer.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANT Safe
PROPERTY Progress
''')
        result = run(["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                      f"-Djava.io.tmpdir={folder}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                      "-fp", "0", "-seed", "1", "Offer"], cwd=folder, text=True, stdout=PIPE, stderr=STDOUT, timeout=90)
    negative = fault != "none"
    marker = "Invariant Safe is violated" if negative else "No error has been found"
    if fault == "ungrouped":
        marker = "Temporal properties were violated"
    last = result.stdout.rsplit("State ", 1)[-1]
    if bool(result.returncode) != negative or marker not in result.stdout or any(w not in last for w in FAULTS[fault]):
        raise ValueError(result.stdout[-1800:])
    print(fault, marker, next(line for line in reversed(result.stdout.splitlines()) if "distinct states" in line))


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if sha256(jar.read_bytes()).hexdigest() != PIN:
        raise ValueError("use pinned TLC")
    for mode in FAULTS:
        check(jar, mode)
