"""Check the retirement window and require TLC to refute three shortcuts."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[6] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(targeted, control="", spec="Spec"):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / "Handoff.tla", work)
        Path(work, "Handoff.cfg").write_text(f"""SPECIFICATION {spec}
CONSTANT Targeted = {str(targeted).upper()}
INVARIANTS Accounting {control}
PROPERTY Progress
""")
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Handoff"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = result.stdout
    if control:
        expected = f"Invariant {control} is violated" in output
    elif spec == "Base":
        expected = "Temporal properties were violated" in output and "Stuttering" in output
    else:
        expected = "No error has been found" in output
    if not expected or bool(result.returncode) != bool(control or spec == "Base"):
        raise ValueError(output[-3000:])
    trace = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    count = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(f"{targeted=} {spec} {control}", " -> ".join(trace) or count)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check(False)
    check(True)
    check(False, "WindowMeansCall")
    check(True, "WindowMeansCall")
    check(True, "NeverAllCleaning")
    check(True, "CleanupBlocksAccept")
    check(True, spec="Base")
