"""Bounded cancellation schedules and an expected counterexample (#151)."""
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
    fault, violation = case
    config = (HERE / "CancelWindow.cfg").read_text()
    if violation == "WindowSurvives":
        config += "INVARIANT WindowSurvives\n"
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "CancelWindow.tla", folder)
        Path(folder, "CancelWindow.cfg").write_text(config.replace('"none"', f'"{fault}"'))
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx512m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "CancelWindow"], cwd=folder,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
    output = result.stdout
    expected = f"Invariant {violation} is violated" if violation else "No error has been found"
    if expected not in output or (result.returncode == 0) != (violation is None):
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    steps = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    if violation == "WindowSurvives":
        if steps != ["Initial", "Sample", "Claim", "Cancel", "ReadCancelled", "Send", "Arrive", "Shutdown",
                     "ServeWaiter"]:
            raise ValueError(output[-3000:])
    return f"{fault}: {expected}. {counts}" + ("\n" + " -> ".join(steps) if steps else "")


def main():
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    cases = [("none", None), ("none", "WindowSurvives"),
             ("skip", "ReadableSurvives"), ("drop", "PositiveSurvives")]
    with ThreadPoolExecutor(2) as pool:
        for line in pool.map(check, cases):
            print(line, flush=True)


if __name__ == "__main__":
    main()
