"""Compare the two-byte and final-balance checks with a one-byte probe."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[4] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(refund, one):
    config = f"""SPECIFICATION Spec
CONSTANT Refund = {str(refund).upper()}
INVARIANTS Accounting Final Before Two {"One" if one else ""}
PROPERTY Progress
"""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Short.tla", folder)
        Path(folder, "Short.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Short"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    failure = refund and one
    expected = "Invariant One is violated" if failure else "No error has been found"
    if expected not in output or (result.returncode != 0) != failure:
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    print(f"refund={refund} one={one}: {expected}. {counts}")
    if failure:
        actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
        last = output.rsplit("State ", 1)[-1]
        if actions != ["Initial", "Try", "Try", "Decode", "Try"] or not all(
                item in last for item in ('framing = "chunked"', 'phase = "paused"',
                                         "held = 3", "probe = 1", "seen = <<100, 0>>")):
            raise ValueError(output[-3000:])
        print(" -> ".join(actions), "chunked, paused, admitted one, held three")


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check(False, True)
    check(True, False)
    check(True, True)
