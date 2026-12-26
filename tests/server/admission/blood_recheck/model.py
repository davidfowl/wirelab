"""Run the Blood idle-worker model and check the omission, late arrival and quota controls."""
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


def run(module, config):
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / f"{module}.tla", folder)
        Path(folder, f"{module}.cfg").write_text(config)
        # Keep TLC deadlock checking on. Only terminal states may self-loop.
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx512m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", module], cwd=folder,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
    return result.returncode, result.stdout


def check(name, config, failure=None, trace=None, *, module="Select"):
    code, output = run(module, config)
    expected = f"Invariant {failure} is violated" if failure else "No error has been found"
    if expected not in output or (code == 0) != (failure is None):
        raise ValueError(output[-3000:])
    steps = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    if failure and (steps != trace or 'outcome = "expired"' not in output):
        raise ValueError(output[-3000:])
    print(name, expected, [s for s in output.splitlines() if "distinct states found" in s][-1])
    if steps:
        print(" -> ".join(steps))


def check_turns():
    config = (HERE / "Turns.cfg").read_text()
    check("quota", config, module="Turns")
    for altered, failure, balance in (("EarlyClose = TRUE", "ExactReply", 98),
                                      ("Debit = 2", "Accounting", 97)):
        key = "Debit = 1" if altered.startswith("Debit") else "EarlyClose = FALSE"
        code, output = run("Turns", config.replace(key, altered))
        trace = re.findall(r"^State \d+: <(\w+) ", output, re.M)
        if (code == 0 or f"Action property {failure} is violated" not in output or
                trace != ["Initial", "Select", "Positive", "Complete", "Reply"] or
                f"remaining = {balance}" not in output):
            raise ValueError(output[-3000:])
        print(altered, "rejected by", failure, "at reply 2 with balance", balance)
    # Suppress only the step check so TLC can exhibit the resulting infinite cycle.
    starvation = config.replace("Debit = 1", "Debit = 0").replace("PROPERTY Accounting", "")
    code, output = run("Turns", starvation)
    trace = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    if (code == 0 or "Temporal properties were violated" not in output or
            trace != ["Initial", "Select", "Positive", "Complete"] or
            "Back to state 1: <Reply " not in output or
            output.count('waiter = "queued"') != len(trace)):
        raise ValueError(output[-3000:])
    print("without debit: queued waiter can starve", " -> ".join(trace + ["Reply", "Select", "..."]))


def main():
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    config = (HERE / "Select.cfg").read_text()
    check_turns()
    check("recheck", config)
    check("old", config.replace("Recheck = TRUE", "Recheck = FALSE"), "Preserved",
          ["Initial", "First", "Arrive", "Choose", "Omit", "Dispose"])
    check("late", config + "INVARIANT ThroughDisposition\n", "ThroughDisposition",
          ["Initial", "First", "Choose", "FinalRead", "Arrive", "Dispose"])


if __name__ == "__main__":
    main()
