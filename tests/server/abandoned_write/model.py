"""Replay the one-write failure model and check each counterexample."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[3] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(fault, *, total_only=False):
    expected = None if total_only or fault == "none" else (
        "SafeLease" if fault == "skipJoin" else "Once" if fault == "early" else "FirstCause")
    config = f"""SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Once SafeLease {"" if total_only else "FirstCause"}
PROPERTY Progress
"""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Outcome.tla", folder)
        Path(folder, "Outcome.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Outcome"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    verdict = f"Invariant {expected} is violated" if expected else "No error has been found"
    if verdict not in output or bool(result.returncode) != bool(expected):
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    print(f"{fault} total_only={total_only}: {verdict}. {counts}")
    if expected:
        last = output.rsplit("State ", 1)[-1]
        actual = dict(re.findall(r'^/\\ (\w+) = "?(\w+)"?$', last, re.M))
        first, outcome = actual["first"], actual["outcome"]
        valid = {
            "previous": first == "application" and outcome == actual["cause"],
            "reverse": first in ("abort", "timeout") and outcome == "application",
            "all": first == "transport" and outcome == "application",
            "late": "CancelSelf" in output and first == "application"
                    and outcome in ("abort", "timeout") and outcome == actual["cause"],
            "early": actual["phase"] == "self" and actual["leased"] == "TRUE",
            "skipJoin": actual["leased"] == "TRUE",
        }
        if not valid[fault] or actual["count"] != "1":
            raise ValueError(output[-3000:])
        print(" -> ".join(re.findall(r"^State \d+: <(\w+) ", output, re.M)), actual)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check("none")
    check("previous", total_only=True)
    for fault in ("previous", "reverse", "all", "late", "early", "skipJoin"):
        check(fault)
