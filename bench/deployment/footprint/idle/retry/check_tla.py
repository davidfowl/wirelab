"""Check retry, pending memory and the report that races with rearming."""
from hashlib import sha256
import os
from pathlib import Path
from shutil import copy
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.environ.get("TLC_JAR", HERE.parents[5] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
CASES = {
    "none": "No error has been found",
    "parkFull": "Invariant Empty is violated",
    "falseEOF": "Invariant Answer is violated",
    "clearLate": "Invariant Remembered is violated",
    "missStop": "Deadlock reached",
    "spin": "Temporal properties were violated",
}


def check(fault, expected):
    with TemporaryDirectory() as tmp:
        copy(HERE / "IdleRetry.tla", tmp)
        Path(tmp, "IdleRetry.cfg").write_text(f"""CONSTANT Fault = "{fault}"
SPECIFICATION Spec
INVARIANTS Empty Answer Remembered
PROPERTY Progress
""")
        proc = subprocess.run(["java", f"-Djava.io.tmpdir={tmp}", "-Xmx256m", "-cp", JAR,
                               "tlc2.TLC", "-workers", "1", "IdleRetry"],
                              cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=60)
        if expected not in proc.stdout or (proc.returncode == 0) != (fault == "none"):
            raise ValueError(fault + "\n" + proc.stdout[-2000:])
        counts = next(line for line in proc.stdout.splitlines() if "distinct states found" in line)
        print(fault, expected, counts)
        if fault == "clearLate":
            print("\n".join(line for line in proc.stdout.splitlines() if line.startswith("State ")))


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    for case, verdict in CASES.items():
        check(case, verdict)
