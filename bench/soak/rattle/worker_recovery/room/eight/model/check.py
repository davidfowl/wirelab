"""Check both probe orders and require the eight-worker stall."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[7] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(workers, after, stall=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / "Headroom.tla", work)
        Path(work, "Headroom.cfg").write_text(f"""SPECIFICATION Spec
CONSTANTS Workers = {workers} ProbeAfter = {after}
INVARIANTS Capacity Order
PROPERTY Progress
""")
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Headroom"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = result.stdout
    last = output.rsplit("State ", 1)[-1]
    witness = ("granted = 8", "seen = 8", "answer = 33", "sent = 0", "returned = 0")
    if stall:
        if not (result.returncode and "Deadlock reached" in output and all(s in last for s in witness)):
            raise ValueError(output[-3000:])
    elif result.returncode or "No error has been found" not in output:
        raise ValueError(output[-3000:])
    count = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(workers, after, "deadlock" if stall else "progress", count)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check(8, 7)
    check(9, 8)
    check(8, 8, stall=True)
