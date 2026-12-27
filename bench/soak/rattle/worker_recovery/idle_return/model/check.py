"""Check eventual service and require a trace with no worker free at arrival."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

JAR = Path(os.getenv("TLC_JAR", "../scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(keep_one=False, allow_skip=False, witness=None):
    invariants = ["Accounting", "Ownership"]
    if keep_one:
        invariants.append("AlwaysReady")
    if witness:
        invariants.append(witness)
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("IdlePool.tla"), work)
        Path(work, "IdlePool.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT KeepOne = {str(keep_one).upper()}
CONSTANT AllowSkip = {str(allow_skip).upper()}
INVARIANTS {" ".join(invariants)}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "IdlePool"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if witness:
        steps = re.findall(r"^State \d+: <(\w+)", output, re.M)[1:]
        last = output.rsplit("State ", 1)[-1]
        expected, markers = {
            "AlwaysReady": (["Timeout", "Timeout", "Arrive"],
                            ('phase = <<"trimming", "trimming">>', 'job = "queued"', "free = 0")),
            "NoDeferral": (["Timeout", "Skip"], ('"deferred"', '"trimming"', "free = 1")),
        }[witness]
        if (not run.returncode or f"Invariant {witness} is violated" not in output
                or steps != expected or not all(s in last for s in markers)):
            raise ValueError(output[-3000:])
        print(witness, "violated:", " -> ".join(steps))
    elif run.returncode or "No error has been found" not in output:
        raise ValueError(output[-3000:])
    else:
        print("KeepOne", keep_one, "AllowSkip", allow_skip, next(line for line in reversed(output.splitlines()) if "distinct states found" in line))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    check(witness="AlwaysReady")
    check(keep_one=True)
    check(keep_one=True, allow_skip=True)
    check(keep_one=True, allow_skip=True, witness="NoDeferral")
