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


def check(stronger=False, keep_one=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("IdlePool.tla"), work)
        Path(work, "IdlePool.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT KeepOne = {str(keep_one).upper()}
INVARIANTS Accounting Ownership {"AlwaysReady" if stronger or keep_one else ""}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "IdlePool"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if stronger:
        steps = re.findall(r"^State \d+: <(\w+)", output, re.M)[1:]
        last = output.rsplit("State ", 1)[-1]
        if (not run.returncode or "Invariant AlwaysReady is violated" not in output
                or steps != ["Timeout", "Timeout", "Arrive"]
                or not all(s in last for s in ('phase = <<"trimming", "trimming">>', 'job = "queued"', "free = 0"))):
            raise ValueError(output[-3000:])
        print("AlwaysReady violated:", " -> ".join(steps))
    elif run.returncode or "No error has been found" not in output:
        raise ValueError(output[-3000:])
    else:
        print("KeepOne", keep_one, next(line for line in reversed(output.splitlines()) if "distinct states found" in line))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    check(True)
    check(keep_one=True)
