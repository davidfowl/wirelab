"""Run the bounded two-slot startup schedules and require their counterexamples."""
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


def check(n, mode, fault="none", expected=None, one_turn=False):
    spec = "Unfair" if fault == "unfair" else "Spec"
    config = f"""SPECIFICATION {spec}
CONSTANTS N = {n} Mode = "{mode}" Fault = "{fault}"
INVARIANTS Ready Ordered Admission Backlog Prefix {"OneTurn" if one_turn else ""}
PROPERTY Progress
"""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Startup.tla", folder)
        Path(folder, "Startup.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Startup"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    verdict = ("Temporal properties were violated" if expected == "Progress" else
               f"Invariant {expected} is violated" if expected else "No error has been found")
    if verdict not in output or bool(result.returncode) != bool(expected):
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    print(n, mode, fault, verdict, counts, flush=True)
    if not expected:
        return
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    last = re.split(r"^State \d+: <\w+ ", output, flags=re.M)[-1]
    fields = dict(re.findall(r'^/\\ (\w+) = (.+)$', last, re.M))
    witness = {
        "Progress": "Stuttering" in output,
        "Ready": actions == ["Initial", "AcceptB"] and fields.get("published") == "FALSE",
        "Ordered": fields.get("replies") == "<<2>>",
        "OneTurn": fields.get("atB") == str(n) and actions.count("CallA") == n,
        "Backlog": fields.get("b") == "1" and actions[-1] == "AcceptB",
        "Admission": fields.get("extra") == "TRUE" and actions[-1] == "AcceptC",
    }
    if not witness[expected]:
        raise ValueError(output[-3000:])
    print(" -> ".join(actions), fields, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    for length in (1, 16, 99):
        check(length, "drain")
        check(length, "held", one_turn=True)
    check(4, "partial")
    check(2, "partial", "early", "Ready")
    check(1, "stop")
    check(1, "slots")
    check(2, "drain")
    check(2, "drain", expected="OneTurn", one_turn=True)
    check(2, "drain", "wrongReply", "Ordered")
    check(1, "stop", "ignoreStop", "Backlog")
    check(1, "slots", "thirdSlot", "Admission")
    check(2, "partial", "unfair", "Progress")
