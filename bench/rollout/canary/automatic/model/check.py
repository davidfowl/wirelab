"""Replay both orders of the guard's two filesystem operations."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.environ["TLC_JAR"]).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(first):
    with TemporaryDirectory() as work:
        shutil.copy(HERE / "Lease.tla", work)
        Path(work, "Lease.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT RevokeFirst = {str(first).upper()}
INVARIANT Withdrawn
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "Lease"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if first:
        if run.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
    else:
        steps = re.findall(r"^State \d+: <(\w+) ", output, re.M)
        last = output.rsplit("State ", 1)[-1]
        if (not run.returncode or "Invariant Withdrawn is violated" not in output or
                steps[-5:] != ["Approve", "Expire", "Remove", "Link", "Revoke"] or
                'guard = "done"' not in last or "enabled = TRUE" not in last):
            raise RuntimeError(output[-3000:])
        print("Reversed order rejected:", " -> ".join(steps[-5:]))


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check(True)
    check(False)
