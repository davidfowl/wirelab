"""Check the exceptional producer exit independently of the normal writer exit."""
from pathlib import Path
import hashlib
import os
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[3] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(fault, expected=None, *, focus="any", accounting=False):
    config = f"""SPECIFICATION {"Base" if fault == "unfair" else "Spec"}
CONSTANTS Fault = "{fault}" Focus = "{focus}"
INVARIANTS SafeLease Once {"" if accounting else "FirstCause"}
PROPERTY Progress
"""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Token.tla", folder)
        Path(folder, "Token.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Token"], cwd=folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    verdict = ("Temporal properties were violated" if expected == "Progress" else
               f"Invariant {expected} is violated" if expected else "No error has been found")
    if verdict not in output or bool(result.returncode) != bool(expected):
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    print(fault, focus, "accounting only" if accounting else "full", verdict, counts, flush=True)
    if not expected:
        return

    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    last = re.split(r"^State \d+: <\w+ ", output, flags=re.M)[-1]
    fields = dict(re.findall(r'^/\\ (\w+) = "?(\w+)"?$', last, re.M))
    if fault == "old":
        signal, outcome = ("HostStop", "cancelled") if focus == "host" else ("FireTimer", "timeout")
        valid = (actions == ["Initial", "Catch", signal, "FinishIO", "Dispose", "Publish"] and
                 fields["same"] == "TRUE" and fields["elapsed"] == "1499999" and
                 fields["outcome"] == outcome and fields["count"] == "1")
    elif fault == "token":
        valid = fields["same"] == "TRUE" and fields["elapsed"] == "1499999" and fields["outcome"] == "timeout"
    elif fault == "strict":
        valid = fields["same"] == "TRUE" and fields["elapsed"] == "1500000" and fields["outcome"] == "application"
    elif fault == "ignoreToken":
        valid = fields["same"] == "FALSE" and int(fields["elapsed"]) >= 1500000 and fields["outcome"] == "timeout"
    elif fault == "early":
        valid = fields["leased"] == "TRUE" and fields["count"] == "1" and fields["phase"] == "waiting"
    elif fault == "skipJoin":
        valid = fields["leased"] == "TRUE" and fields["phase"] == "disposed"
    elif fault == "unfair":
        valid = "Stuttering" in output and fields["phase"] == "waiting" and fields["leased"] == "TRUE"
    else:
        raise ValueError(fault)
    if not valid:
        raise ValueError(output[-3000:])
    print(" -> ".join(actions), fields, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check("none")
    check("old", accounting=True)
    for signal in ("host", "timer"):
        check("old", "FirstCause", focus=signal)
    check("token", "FirstCause")
    check("strict", "FirstCause")
    check("ignoreToken", "FirstCause")
    check("early", "Once")
    check("skipJoin", "SafeLease")
    check("unfair", "Progress")
