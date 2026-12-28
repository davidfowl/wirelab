"""Check loss during drain, including a full queue and a blocked connect."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[3] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(name, standby=True, blocked=False, overfill=False, failure=None):
    config = f"""SPECIFICATION Pressure
CONSTANTS Standby = {str(standby).upper()} BlockTransfer = {str(blocked).upper()} Overfill = {str(overfill).upper()}
INVARIANTS OneSlot Capacity Ordering Outcome
PROPERTY Progress
"""
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE.parent / "ActivationLoss.tla", tmp)
        shutil.copy(HERE / "QueueLoss.tla", tmp)
        Path(tmp, "QueueLoss.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={tmp}", "-Xmx128m", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1",
             "-cp", str(JAR), "tlc2.TLC", "-workers", "1", "-fp", "0", "-seed", "1", "QueueLoss"],
            cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
    log = result.stdout
    expected = failure or "No error has been found"
    if expected not in log or (result.returncode == 0) != (failure is None):
        raise RuntimeError(log[-3000:])
    if failure:
        final = log.rsplit("State ", 1)[-1]
        marks = ['early |-> "queued"', 'gap |-> "queued"']
        marks += (['extra = "queued"', 'post = "granted"'] if overfill else
                  ['extra = "gone"', 'refs = {"standby"}', 'exited = TRUE', 'post = "replied"'])
        if not all(mark in final for mark in marks):
            raise RuntimeError(final)
    print(name, expected, next(line for line in log.splitlines() if line[:1].isdigit() and "distinct states found" in line))


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("standby")
    check("rebind", standby=False)
    check("overfill", overfill=True, failure="Invariant Capacity is violated")
    check("missing transfer", blocked=True, failure="Deadlock reached")
