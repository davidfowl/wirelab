"""Check both committed callback paths and require exact timing counterexamples."""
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
TIMEOUT = {"producer": "ResponseTimeout", "handoff": "HandoffTimeout"}


def check(fault, paths):
    config = f"""SPECIFICATION Spec
CONSTANTS Fault = "{fault}"
          Paths = {{{", ".join(f'"{p}"' for p in paths)}}}
INVARIANTS Once FirstCause CloseRoute
PROPERTY Progress
"""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Timer.tla", folder)
        Path(folder, "Timer.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Timer"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    expected = {"none": "No error has been found", "metric": "Invariant CloseRoute is violated"}.get(
        fault, "Invariant FirstCause is violated")
    if expected not in output or (result.returncode == 0) != (fault == "none"):
        raise ValueError(output[-3000:])
    counts = [s for s in output.splitlines() if "distinct states found" in s][-1]
    print(*paths, fault, expected, counts)
    if fault == "none":
        return
    path, = paths
    steps = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    last = output.rsplit("State ", 1)[-1]
    actual = dict(re.findall(r'^/\\ (\w+) = "?(\w+)"?$', last, re.M))
    pair = ["Catch", "Advance"] if fault == "late" else ["Advance", "Catch"]
    first, wrong = TIMEOUT[path], "ApplicationFailed"
    if fault == "late":
        first, wrong = wrong, first
    if fault == "metric":
        wrong = first
    if (steps != ["Initial", *pair, "Finish"] or actual != dict(
            path=path, phase="settled", tick="1", delivered="FALSE", host="FALSE", first=first,
            saved=first if fault == "metric" else "ApplicationFailed", outcome=wrong, count="1", live="TRUE")):
        raise ValueError(output[-3000:])
    print(" -> ".join(steps), first, "lost the drain" if fault == "metric" else "reported as " + wrong)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check("none", tuple(TIMEOUT))
    for path in TIMEOUT:
        for fault in ("token", "late"):
            check(fault, (path,))
    check("metric", ("producer",))
