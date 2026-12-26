"""Check the shared counter, then separate final recovery from live admission."""
from concurrent.futures import ThreadPoolExecutor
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


def check(case):
    fault, invariants, expected = case
    # Keep the adverse schedules on the two-byte live test boundary.
    config = f"""SPECIFICATION Spec
CONSTANTS Fault = "{fault}" Focused = {str(bool(expected)).upper()}
INVARIANTS {invariants}
PROPERTY Recovery
"""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Refund.tla", folder)
        Path(folder, "Refund.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Refund"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    verdict = ("Temporal properties were violated" if expected == "Recovery" else
               f"Invariant {expected} is violated" if expected else "No error has been found")
    if verdict not in output or bool(result.returncode) != bool(expected):
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    label = f"{fault} [{invariants}]: {verdict}. {counts}"
    if not expected:
        return label
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    last = re.split(r"^State \d+: <\w+ ", output, flags=re.M)[-1]
    fields = dict(re.findall(r'^/\\ (\w+) = (.+)$', last, re.M))
    if expected == "Recovery":
        if "Stuttering" not in output or fields.get("refunds") != "0":
            raise ValueError(output[-2500:])
    elif expected == "Admission":
        if fields["probe"] != '"held"' or fields["survivor"] != "TRUE":
            raise ValueError(last)
    elif expected == "AfterBoth":
        if fields["lease" if fault == "taskOnly" else "app"] != "TRUE":
            raise ValueError(last)
    return f"{label}\n{' -> '.join(actions)} {fields}"


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    full = "Once AfterBoth Balance Admission"
    cases = [("none", full, None)]
    for fault in ("taskOnly", "writeOnly"):
        cases.extend([(fault, "Once", None), (fault, full, "AfterBoth"), (fault, "Admission", "Admission")])
    cases.extend([("reset", full, "Balance"), ("double", full, "Once"), ("leak", full, "Recovery")])
    with ThreadPoolExecutor(2) as pool:
        for line in pool.map(check, cases):
            print(line, flush=True)
