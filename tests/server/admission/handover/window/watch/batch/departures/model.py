"""Check a full watcher, including departures between selection and commit."""
from hashlib import sha256
import os
from pathlib import Path
from shutil import copy
from subprocess import run, PIPE, STDOUT
from tempfile import TemporaryDirectory

PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(jar, fault):
    with TemporaryDirectory() as folder:
        copy(Path(__file__).with_name("Admission.tla"), folder)
        Path(folder, "Admission.cfg").write_text(f'''SPECIFICATION Spec
CONSTANTS Slots = 4 Limit = 3 Fault = "{fault}"
INVARIANT Safe
PROPERTY Progress
''')
        result = run(["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                      f"-Djava.io.tmpdir={folder}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                      "-fp", "0", "-seed", "1", "Admission"], cwd=folder, text=True,
                     stdout=PIPE, stderr=STDOUT, timeout=90)
    negative = fault != "refill"
    marker = "Invariant Safe is violated" if negative else "No error has been found"
    last = result.stdout.rsplit("State ", 1)[-1]
    witness = {
        "refill": (),
        "stale": ("<GiveUp ", "departed = 1", "admitted = 0", "invalid = TRUE"),
        "batch": ("<GiveUp ", "admitted = 1", "retired = 1", "departed = 1", "sent = 1", "invalid = TRUE"),
        "batchFixed": ("<GiveUp ", "admitted = 1", "retired = 2", "departed = 0", "sent = 1", "invalid = TRUE"),
    }
    if (bool(result.returncode) != negative or marker not in result.stdout
            or not all(token in last for token in witness[fault])):
        raise ValueError(result.stdout[-2200:])
    print(fault, marker, next(line for line in reversed(result.stdout.splitlines()) if "distinct states found" in line))


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    if sha256(jar.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    for mode in ("refill", "stale", "batch", "batchFixed"):
        check(jar, mode)
