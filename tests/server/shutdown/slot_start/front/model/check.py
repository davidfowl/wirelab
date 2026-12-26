"""Check worker release and deliberate faults in both startup models."""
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


def run(model, fault, limit, rules):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / f"{model}.tla", work)
        Path(work, f"{model}.cfg").write_text(f'''SPECIFICATION Spec
CONSTANTS Limit = {limit} Fault = "{fault}"
INVARIANT {rules}
PROPERTY Progress
''')
        result = subprocess.run(
            ["java", "-Xmx256m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", model],
            cwd=work, text=True, timeout=90, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return result


def check(fault, limit):
    result = run("Wave", fault, limit, "Safe")
    output = result.stdout
    last = output.rsplit("State ", 1)[-1]
    if fault == "stopFirst":
        expected = ("Deadlock reached" in output and 'decision = "run"' in last
                    and "stopped = TRUE" in last and "waiting = 2" in last
                    and "gates = {1}" in last and "passed = {1}" in last)
    elif fault == "ignoreFalse":
        expected = ("Invariant Safe is violated" in output
                    and 'decision = "reject"' in last and "attempted = TRUE" in last)
    else:
        expected = "No error has been found" in output
    if (result.returncode == 0) != (fault == "none") or not expected:
        raise RuntimeError(output[-3000:])
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    stats = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(fault, limit, " -> ".join(actions) if actions else stats, flush=True)


def fanout(fault, limit, strong=True):
    rules = "NoRejectedAccept"
    if strong or fault != "falseLast":
        rules += " SameDecision"
    if strong or fault != "late":
        rules += " NoLateAttempt"
    result = run("Fanout", fault, limit, rules)
    output = result.stdout
    if fault == "none" or not strong:
        valid = result.returncode == 0 and "No error has been found" in output
    else:
        last = output.rsplit("State ", 1)[-1]
        reason = {"skipLast": "Deadlock reached", "falseLast": "Invariant SameDecision is violated",
                  "late": "Invariant NoLateAttempt is violated"}[fault]
        valid = (result.returncode != 0 and reason in output and f"n = {limit}" in last
                 and "grant = TRUE" in last and "stopped = TRUE" in last
                 and "positive = {1}" in last)
    if not valid:
        raise RuntimeError(output[-3000:])
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    stats = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print("Fanout", fault, limit, rules, " -> ".join(actions) if actions else stats, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("none", 9)
    check("stopFirst", 2)
    check("ignoreFalse", 2)
    fanout("none", 8)
    fanout("skipLast", 2)
    fanout("falseLast", 8, strong=False)
    fanout("falseLast", 2)
    fanout("late", 8, strong=False)
    fanout("late", 1)
