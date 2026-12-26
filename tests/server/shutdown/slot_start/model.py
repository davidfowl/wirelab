"""Check inherited-listener startup, including the gap between exit and join."""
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
    n, fault, rule, violation = case
    extended = fault in ("stop", "late", "aggregate", "mask")
    config = f'''SPECIFICATION Spec
CONSTANTS N = {n} Fault = "{fault}" Extended = {str(extended).upper()}
INVARIANTS Committed {rule} Preserved
PROPERTY Progress
'''
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Startup.tla", folder)
        Path(folder, "Startup.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Startup"], cwd=folder,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
    output = result.stdout
    trace = ""
    if not violation:
        valid = result.returncode == 0 and "No error has been found" in output
    else:
        steps = {
            "early": ["Initial", "Launch", "Accept"],
            "skip": ["Initial", "Launch", "Fail", "Publish", "Rethrow"],
            "settled": ["Initial", "Launch", "Fail", "Publish", "ExitSlot", "Rethrow"],
            "late": ["Initial", "Stop", "Launch", "Publish", "Accept"],
            "aggregate": ["Initial", "Launch", "FailPool", "Publish", "Accept"],
            "mask": ["Initial", "Stop", "Fail", "Publish", "Rethrow"],
        }[fault]
        actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
        valid = (result.returncode != 0 and f"Invariant {violation} is violated" in output
                 and actions == steps)
        trace = f" {violation}: " + " -> ".join(actions)
    if not valid:
        raise ValueError(output[-3000:])
    counts = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    return f"{n} {fault} {rule} {counts}{trace}"


def main():
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    cases = [(n, mode, "Drained", None) for mode in ("none", "stop") for n in (1, 2, 3)] + [
        (3, "early", "Drained", "Committed"),
        (3, "skip", "Drained", "Drained"),
        (3, "skip", "Settled", "Settled"),
        (3, "settled", "Settled", None),
        (3, "settled", "Drained", "Drained"),
        (1, "late", "Drained", "Committed"),
        (1, "aggregate", "Drained", "Committed"),
        (1, "mask", "Drained", "Drained"),
    ]
    with ThreadPoolExecutor(2) as pool:
        for result in pool.map(check, cases):
            print(result, flush=True)


if __name__ == "__main__":
    main()
